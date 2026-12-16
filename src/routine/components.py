"""A collection of classes used to execute a Routine."""

import math
import time
from dataclasses import dataclass
from random import uniform

from src.common import config, settings, utils
from src.common.action_types import ACTION_TIMING, ActionType
from src.common.bot_state import BotState
from src.common.closed_loop import legacy as closed_loop
from src.common.command_timing import t
from src.common.movement import MicroWalker, do_flash_jump, rope_with_monitoring, wait_for_y_stable
from src.common.movement_state import movement_state
from src.common.timing import adaptive_sleep, timing
from src.common.vkeys import (
    hold_mobbing_key,
    key_down,
    key_up,
    press,
    release_all_mobbing_keys,
    release_mobbing_key,
    restore_all_mobbing_keys,
)
from src.command_book.constants import ADJUST_COMMAND, MOVE_COMMAND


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
        elif type(args[0]) is not dict:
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

    def _init_frequency_counter(self, frequency, skip):
        """Shared by Point/Jump: run every Nth pass, optionally starting
        already-skipped. Call from __init__; use with _increment_counter()."""
        self.frequency = settings.validate_nonnegative_int(frequency)
        self.counter = int(settings.validate_boolean(skip))

    @utils.run_if_enabled
    def _increment_counter(self):
        """Increments this Component's counter, wrapping back to 0 at the upper bound."""
        self.counter = (self.counter + 1) % self.frequency


class Point(Component):
    """Represents a location in a user-defined routine."""

    id = '*'

    def __init__(self, x, y, frequency=1, skip='False', adjust='False'):
        super().__init__(locals())
        self.x = float(x)
        self.y = float(y)
        self.location = (self.x, self.y)
        self._init_frequency_counter(frequency, skip)
        self.adjust = settings.validate_boolean(adjust)
        if not hasattr(self, 'commands'):       # Updating Point should not clear commands
            self.commands = []

    def main(self):
        """Executes the set of actions associated with this Point."""

        if self.counter == 0:
            if config.debug_adjust:
                print(f"[Point] → ({self.x:.3f}, {self.y:.3f}) adj={self.adjust} "
                      f"cmds={[c.id for c in self.commands]}")
            move = config.bot.command_book[MOVE_COMMAND]
            move(*self.location).execute()
            if self.adjust:
                adjust = config.bot.command_book[ADJUST_COMMAND]
                adjust(*self.location).execute()
            for command in self.commands:
                command.execute()
        self._increment_counter()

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
        self._init_frequency_counter(frequency, skip)
        self.link = None

    def main(self):
        if self.link is None:
            print(f"\n[!] Label '{self.label}' does not exist.")
        else:
            if self.counter == 0:
                config.routine.index = self.link.index
            self._increment_counter()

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
          - BUFF: applies post-delay for animation completion
          - SKILL/ATTACK: applies standard post-delay
          - RAW: no framework timing (manual control in main())

        Mobbing keys (e.g., WAB, Plum Blossom) are automatically released
        before executing and restored after for all action types except
        RAW, FLASH_JUMP, and DROP (which work fine during keydown holds).

        All post-delays include ±15% jitter for anti-detection.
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
            settle = timing_cfg.pre_settle
            if config.debug_adjust:
                print(f"  [exec] pre_settle: {settle*1000:.0f}ms")
            time.sleep(settle)

        # --- Release mobbing keys for non-flash-jump, non-raw, non-drop actions ---
        needs_release = self.ACTION_TYPE not in (ActionType.RAW, ActionType.FLASH_JUMP, ActionType.DROP)
        if needs_release:
            if config.debug_adjust:
                print("  [exec] releasing mobbing keys")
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
                print("  [exec] restoring mobbing keys")
            restore_all_mobbing_keys()

        # --- Post-delay (jittered) ---
        base_delay = self.POST_DELAY if self.POST_DELAY is not None else timing_cfg.post_delay
        if base_delay > 0 and timing_cfg.jitter > 0:
            actual = base_delay * uniform(1.0 - timing_cfg.jitter, 1.0 + timing_cfg.jitter)
            if config.debug_adjust:
                print(f"  [exec] post_delay: {actual*1000:.0f}ms "
                      f"(base={base_delay:.3f} jitter={timing_cfg.jitter})")
            time.sleep(actual)
        elif base_delay > 0:
            actual = base_delay
            if config.debug_adjust:
                print(f"  [exec] post_delay: {actual*1000:.0f}ms (base={base_delay:.3f})")
            time.sleep(actual)

    @staticmethod
    def _wait_grounded(timeout: float = 0.5):
        """Wait until Y-position is stable (character has landed).

        Polls player Y-position at ~40Hz. Returns when Y hasn't changed
        by more than 0.002 for 2 consecutive polls (~50ms stable).
        Times out after *timeout* seconds to prevent hangs.
        """
        start = time.time()
        stable_count = 0
        last_y = config.player_pos[1]

        while time.time() - start < timeout:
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
#         UpJump as BaseUpJump,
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
        if config.layout is not None:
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


@dataclass(frozen=True)
class BuffEntry:
    """Static configuration for one sub-buff managed by CooldownBuff.

    Exactly one of `key` or `keys` must be set. `keys` fires each key in
    order for buffs that press multiple different keys under one shared
    cooldown (e.g. a summon rotation).

    name:        Unique id used as the cooldown-timer key (e.g. 'lost_soul').
    key:         Single keybind to press.
    keys:        Sequence of keybinds to press in order, alternative to `key`.
    cooldown:    Seconds between activations. For a `verify`-based entry,
                 this is the poll interval instead (see `verify`).
    presses:     Number of times to press each key per activation (default 2).
    down_time:   Key hold duration; None = use t.buff_delay() (default None).
    repeat:      How many times to repeat the full press sequence (default 1).
    extra_sleep: Extra seconds to sleep after activation, for long
                 animations (default 0.0, uses t.sleep_normal() instead).
    post_sleep:  Whether to sleep at all after firing (default True). Set
                 False for buffs that don't need a settle delay.
    verify:      Optional no-arg callable returning True if the buff is
                 still active on screen (e.g. a template match for its
                 icon). When set, the entry is only pressed if `verify()`
                 returns False; otherwise the timer just resets so the
                 next poll happens after `cooldown` seconds. Use this for
                 toggle buffs whose true duration isn't a fixed timer
                 (e.g. Viper's Serpent Screw).
    """
    name: str
    cooldown: float
    key: str = None
    keys: tuple = None
    presses: int = 2
    down_time: float = None
    repeat: int = 1
    extra_sleep: float = 0.0
    post_sleep: bool = True
    verify: object = None


class CooldownBuff(Command):
    """Buff command that manages multiple independently-timed sub-buffs.

    Subclasses declare BUFFS as a list of BuffEntry describing each
    sub-buff's key(s), cooldown, and press pattern. Optionally override
    pre_buff() for one-time setup that must run before the first cycle.

    Class variables (override per command book):
        BUFFS: list[BuffEntry]  (required, defaults to empty list)
    """
    ACTION_TYPE = ActionType.RAW
    BUFFS = []

    def __init__(self):
        super().__init__(locals())
        self._last_fired = {entry.name: 0.0 for entry in self.BUFFS}
        self._pre_buffed = False

    def pre_buff(self):
        """One-time setup run once before the first buff cycle. Override in subclasses."""
        pass

    def main(self):
        if not self._pre_buffed:
            self.pre_buff()
            self._pre_buffed = True

        now = time.time()
        for entry in self.BUFFS:
            last = self._last_fired[entry.name]
            if last != 0.0 and now - last <= entry.cooldown:
                continue
            if entry.verify is not None and entry.verify():
                self._last_fired[entry.name] = now
                continue
            self._fire(entry)
            self._last_fired[entry.name] = now

    def _fire(self, entry):
        down = entry.down_time if entry.down_time is not None else t.buff_delay()
        keys = entry.keys if entry.keys is not None else (entry.key,)
        for _ in range(entry.repeat):
            for key in keys:
                press(key, entry.presses, down_time=down)
        if not entry.post_sleep:
            return
        if entry.extra_sleep:
            time.sleep(utils.rand_float(entry.extra_sleep - 0.2, entry.extra_sleep + 0.2))
        else:
            t.sleep_normal()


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
    """Take the portal (or ladder) the character stands at: press Up until it has moved, then let go.

    Shared by every command book (registered in introspect_command_book). A second Up at the other
    end of a portal comes straight back, so Up is released as soon as the position changes, and
    pressed again only when the press moved nothing.
    """
    ACTION_TYPE = ActionType.RAW
    MAX_PRESSES = 2
    MOVED_MIN = 0.05    # relative minimap distance; settling on the portal is 0.01, the portals in use 0.12 and more
    ARRIVE_S = 0.8      # after letting go: how long a portal may take to show the new position
    POLL_S = 0.01

    def main(self):
        start = config.player_pos
        for attempt in range(1, self.MAX_PRESSES + 1):
            try:
                key_down('up')
                moved = self._wait_moved(start, t.skill_delay())
            finally:
                key_up('up')
            if moved or self._wait_moved(start, self.ARRIVE_S):
                print(f'    [PressUp] moved {start} -> {config.player_pos} on press {attempt}')
                return
            if config.state_manager.state != BotState.ENABLED:
                return
        print(f'    [PressUp] still at {config.player_pos} after {self.MAX_PRESSES} presses')

    def _wait_moved(self, start, timeout_s):
        """True once the character is MOVED_MIN away from START; False after TIMEOUT_S or when the bot stops."""
        deadline = time.perf_counter() + timeout_s
        while time.perf_counter() < deadline and config.state_manager.state == BotState.ENABLED:
            if math.dist(config.player_pos, start) >= self.MOVED_MIN:
                return True
            time.sleep(self.POLL_S)
        return False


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
        # Created fresh in main() — shared with _continuous_walk_to so all
        # of Move's direction-key handling (continuous walk, step()/flash
        # jump dispatch) goes through one tracker, avoiding a desynced/stuck
        # key between two independent trackers.
        self._walker = None

    def _new_direction(self, new):
        """Update direction key state (delegates to the shared MicroWalker)."""
        self._walker.update_direction(new)

    def _release_direction(self):
        """Release any held direction key (delegates to the shared MicroWalker)."""
        self._walker.release_direction()

    def _continuous_walk_to(self, direction, target_x):
        """Walk smoothly to target X by holding direction key continuously.

        Delegates to the shared MicroWalker primitive (src/common/movement.py)
        — the same precision-walking implementation Adjust uses — instead of
        Move's previous simpler independent polling loop.
        """
        self._walker.walk(direction, target_x)

    def main(self):
        counter = self.max_steps
        self._walker = MicroWalker()
        # Read walk threshold from the step function if available. This is
        # an implicit contract: step functions built via movement.py's
        # *_step_factory()/create_step_function() get a walk_threshold
        # attribute stamped on them (movement.py, create_step_function),
        # which Move reads here to match step()'s own internal walk/skill
        # cutoff — so Move uses continuous walk exactly when step() would
        # walk internally, and calls step() when it would flash jump /
        # teleport. A hand-written step function without that attribute
        # silently falls back to WALK_THRESHOLD instead of erroring.
        walk_threshold = getattr(step, 'walk_threshold', self.WALK_THRESHOLD)

        # Move walks directly to the target rather than routing through
        # Layout's quadtree A* search. Layout.shortest_path() has no
        # concept of a direct route being available — it only ever routes
        # through previously-visited points as "closest node in a
        # directional search box," which produces real detours/backtracking
        # once a routine's layout accumulates points from live play (a
        # fresh/empty layout already degrades to a direct [source, target]
        # path, so this matches that good-case behavior unconditionally
        # instead of risking detours as the layout grows). MicroWalker
        # (stuck detection, edge detection, rope/jump dispatch via step())
        # already handles the real complexity of getting from A to B.
        #
        # layout.add() calls below are kept — Adjust._find_rope_search_x()
        # still legitimately uses the accumulated quadtree as a narrow
        # "previously-known-good X near this Y" fallback.
        point = self.target
        toggle = True
        local_error = utils.distance(config.player_pos, point)
        global_error = local_error
        if config.debug_adjust:
            print(f"[Move] target=({self.target[0]:.3f}, {self.target[1]:.3f}) "
                  f"pos=({config.player_pos[0]:.3f}, {config.player_pos[1]:.3f})")

        # Movement telemetry
        movement_state.start('move', self.target, max_steps=self.max_steps, path=[point])
        try:
            while config.state_manager.state == BotState.ENABLED and counter > 0 and \
                    local_error > settings.move_tolerance and \
                    global_error > settings.move_tolerance:
                if toggle:
                    d_x = point[0] - config.player_pos[0]
                    if abs(d_x) > settings.move_tolerance / math.sqrt(2):
                        key = 'left' if d_x < 0 else 'right'
                        if config.debug_adjust:
                            t0 = time.time()
                        if abs(d_x) < walk_threshold:
                            # Smooth continuous walk for short distances
                            self._continuous_walk_to(key, point[0])
                            if config.debug_adjust:
                                print(f"    [Move] walk({key}) {(time.time()-t0)*1000:.0f}ms "
                                      f"pos=({config.player_pos[0]:.3f}, {config.player_pos[1]:.3f})")
                        else:
                            # Flash jump / teleport for long distances
                            self._new_direction(key)
                            step(key, point)
                            if config.debug_adjust:
                                print(f"    [Move] step({key}) {(time.time()-t0)*1000:.0f}ms "
                                      f"pos=({config.player_pos[0]:.3f}, {config.player_pos[1]:.3f})")
                        if config.layout is not None:
                            config.layout.add(*config.player_pos)
                        counter -= 1
                else:
                    d_y = point[1] - config.player_pos[1]
                    if abs(d_y) > settings.move_tolerance / math.sqrt(2):
                        key = 'up' if d_y < 0 else 'down'
                        self._new_direction(key)
                        pre_step_pos = config.player_pos
                        if config.debug_adjust:
                            t0 = time.time()
                        step(key, point)
                        if config.debug_adjust:
                            print(f"    [Move] step({key}) {(time.time()-t0)*1000:.0f}ms "
                                  f"pos=({config.player_pos[0]:.3f}, {config.player_pos[1]:.3f})")
                        # Check if vertical step actually moved the character
                        if utils.distance(config.player_pos, pre_step_pos) > 0.001:
                            if config.layout is not None:
                                config.layout.add(*config.player_pos)
                            counter -= 1
                        else:
                            # Vertical step was no-op (e.g., flash jump can't go up)
                            # Release direction key to prevent rope attachment
                            self._release_direction()
                            if config.debug_adjust:
                                print(f"    [Move] step({key}) no-op, skipping vertical node")
                            break
                local_error = utils.distance(config.player_pos, point)
                global_error = local_error
                toggle = not toggle
        finally:
            # Always release the held direction key and close telemetry, even if
            # the loop raises — otherwise an arrow key stays physically down and
            # the character walks into a wall indefinitely.
            self._walker.release_direction()
            final_error = utils.distance(config.player_pos, self.target)
            success = final_error <= settings.move_tolerance
            movement_state.end(success, final_error)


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

    # Vertical movement configuration — override in command book subclass.
    # 'rope': use rope_with_monitoring (default)
    # 'teleport': use Teleport('up')
    VERTICAL_METHOD = 'rope'
    ROPE_KEY = 'alt'              # Key for rope/ladder (default: Key.ROPE)
    ROPE_CANCEL_KEY = None        # Key to cancel rope (None → use ROPE_KEY)
    JUMP_KEY = 'space'            # Key for jumping (default: Key.JUMP)

    # ===========================================
    # Class-level constants (calculated once)
    # ===========================================
    _SQRT2 = math.sqrt(2)           # Cached for threshold calculation
    # _LONG_DISTANCE/_EDGE_Y_THRESHOLD*/EMA-tuning constants live on
    # MicroWalker now (src/common/movement.py) — _SHORT_DISTANCE stays here
    # since _should_defer_x_for_rope() (state-machine level) also uses it.
    _SHORT_DISTANCE = 0.03          # Fine-tune with small steps
    _PLATFORM_Y_TOLERANCE = 0.025   # Accept Y within this range after rope (platforms have fixed heights)
    # Minimum Y error before triggering vertical movement (avoids rope for rune marker offsets)
    _MIN_Y_MOVEMENT = 0.015
    _RELAXED_Y_MULTIPLIER = 1.5       # Relaxed tolerance multiplier for Y oscillation acceptance
    _MAX_CONSECUTIVE_STUCK = 2        # Break out of X walk deadlocks after N stuck walks
    # Closed-loop walker trial: the walker settles on frames captured after its
    # last input, so its ARRIVED is trusted. One more walk at most, and only
    # when X has been pushed well outside the dead band since (knockback, mobs).
    _CLOSED_LOOP_MAX_X_WALKS = 2
    _CLOSED_LOOP_RETRY_FACTOR = 1.5

    # Velocity prediction tuning — override in command book subclass for
    # classes with different walk speeds (e.g., faster classes need larger
    # _DECEL_TIME because they coast further after key release).
    _DECEL_TIME = 0.022         # Game deceleration coast after key release (seconds)
    _DECEL_CALIBRATION_ALPHA = 0.3  # EMA alpha for self-calibrating deceleration time
    _MARGIN_VELOCITY_SCALE = 0.012  # Stop margin per unit velocity (dynamic, replaces fixed margin)
    _POSITION_LATENCY = 0.015   # Initial capture→position pipeline lag estimate (seconds)

    # EMA velocity estimation constants live on MicroWalker now
    # (src/common/movement.py) — not overridden per command book, so no
    # need to duplicate them here.

    # Minimap pixel quantization — position is discrete, not continuous.
    # Errors below the dead-band are sub-pixel noise and cannot be corrected.
    # Dead-band is intentionally above adjust_tolerance (0.005): errors of
    # 1–1.5 pixels can't be reliably corrected and attempting them causes
    # oscillation (walk overshoot → reverse → overshoot → reversal detect).
    _PIXEL_QUANTUM = 0.0042     # One minimap pixel in normalized units (~1/238)
    _DEAD_BAND = _PIXEL_QUANTUM * 1.5  # Sub-pixel noise threshold (~0.0063)

    # Return values for _micro_walk — aliased from MicroWalker so they can't
    # drift out of sync with the shared primitive's own return codes.
    _WALK_OK = MicroWalker.WALK_OK
    _WALK_EDGE = MicroWalker.WALK_EDGE
    _WALK_STUCK = MicroWalker.WALK_STUCK
    _WALK_FAILED = MicroWalker.WALK_FAILED

    def __init__(self, x, y, max_steps=8):
        super().__init__(locals())
        self.target = (float(x), float(y))
        self.max_steps = settings.validate_nonnegative_int(max_steps)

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
        start = time.perf_counter()
        while time.perf_counter() - start < timeout:
            if config.player_pos != last_pos:
                return True
            time.sleep(poll_interval)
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

    def _release_direction(self):
        """Release any held direction key (delegates to the shared MicroWalker)."""
        self._walker.release_direction()

    # Post-vertical stabilisation: outlast rope-disconnect float phase
    _POST_VERTICAL_MAX_CHECKS = 15
    _POST_VERTICAL_THRESHOLD = 0.002
    _MAX_ROPE_SEARCH_WALKS = 2  # Max layout-guided walks to find valid rope position
    _ROPE_SEARCH_Y_TOLERANCE = 0.03  # Y range for layout node search at target platform
    _ROPE_SEARCH_MIN_DISPLACEMENT = 0.05  # Min X distance to escape dead zone
    _MAX_VERTICAL_DISMOUNTS = 2   # Max rope/ladder dismount attempts when stuck
    _MAX_ROPE_RETRIES = 3         # Max retries from displaced positions before X-correction resumes
    _MAX_SEARCH_WALK_SEGMENTS = 3 # Max walk segments per search (each covers ~0.1)
    _MAX_TOTAL_ROPE_FAILURES = 8  # Total rope failures before giving up on Y entirely
    _ROPE_CLOSE_X_THRESHOLD = 4   # Multiplier of adjust_tolerance for "close enough to rope" check
    _MAX_Y_DRIFT_RESETS = 2       # Max times Y can drift and re-trigger vertical adjustment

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
            if config.layout is None:
                raise AttributeError("layout not loaded")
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
        fallback_x = (
            min(current_x + 0.12, 0.85) if current_x < 0.5 else max(current_x - 0.12, 0.15)
        )
        self._log(f"  → No layout nodes found, fallback walk toward center: X={fallback_x:.3f}")
        return fallback_x

    def _do_vertical_move(self, d_y):
        """
        Execute vertical movement (up/down) and wait for stabilization.

        Uses required_stable=3 to outlast rope-disconnect float phases
        where Y appears stable mid-air for 2-4 frames, plus a post-settle
        verification step to catch false-stables at intermediate positions.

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
            time.sleep(timing.get('input_registration'))
            try:
                self._move_up(target_y=self.target[1])
                self._wait_for_position_update(last_pos)
            finally:
                restore_all_mobbing_keys()
        else:
            self._move_down()
            self._wait_for_position_update(last_pos, timeout=timing.get('position_update') * 50)

        post_vertical_stable = 3
        post_vertical_poll = 0.04
        wait_for_y_stable(
            poll_interval=post_vertical_poll,
            threshold=self._POST_VERTICAL_THRESHOLD,
            required_stable=post_vertical_stable,
            max_checks=self._POST_VERTICAL_MAX_CHECKS,
            settle_time=0.12,
        )

        # Post-settle verification: rope-disconnect float can produce 200ms+ of
        # apparent Y stability at an intermediate position before the character
        # finishes settling to the actual platform. One extra check catches this.
        pre_verify_y = config.player_pos[1]
        time.sleep(post_vertical_poll * 2)
        post_verify_y = config.player_pos[1]
        if abs(post_verify_y - pre_verify_y) > self._POST_VERTICAL_THRESHOLD:
            wait_for_y_stable(
                poll_interval=post_vertical_poll,
                threshold=self._POST_VERTICAL_THRESHOLD,
                required_stable=3,
                max_checks=10,
            )

        new_y = config.player_pos[1]
        self._log(f"    → {new_y:.4f}")

        intended_up = d_y < 0
        moved_correct = (intended_up and new_y < last_y) or \
                        (not intended_up and new_y > last_y)
        new_d_y = abs(self.target[1] - new_y)
        if moved_correct:
            # a rope/drop lands on a new spot: X gets a fresh closed-loop walk allowance
            self._x_walks = 0

        return moved_correct, new_d_y

    def _micro_walk(self, direction, target_x):
        """
        Smooth walking with real-time edge detection and momentum compensation.

        Delegates to the shared MicroWalker primitive (src/common/movement.py)
        so Move and Adjust use the same precision-walking implementation
        instead of two independently-tuned ones.

        Returns:
            _WALK_OK (0): Reached target normally
            _WALK_EDGE (1): Edge was hit (fell off)
            _WALK_STUCK (2): Character didn't move (stuck at wall/boundary)
        """
        return self._walker.walk(direction, target_x)

    def _move_up(self, target_y=None):
        """
        Move upward. Override in command book for class-specific movement.

        Args:
            target_y: Target Y position (normalized 0-1). Use this to cancel
                     rope/teleport early when target is reached.

        Default: rope (VERTICAL_METHOD='rope') or teleport (VERTICAL_METHOD='teleport').
        """
        if self.VERTICAL_METHOD == 'teleport':
            Teleport('up').main()
        else:
            cancel = self.ROPE_CANCEL_KEY or self.ROPE_KEY
            rope_with_monitoring(self.ROPE_KEY, target_y, cancel_key=cancel)

    def _move_down(self):
        """
        Move downward. Override in command book for class-specific movement.
        Default: down-jump off platform

        Important: Includes sufficient wait time for the character to land
        on the platform below before the next movement action.
        """
        try:
            key_down('down')
            time.sleep(timing.get('input_registration'))
            press(self.JUMP_KEY, 1, down_time=0.1)
        finally:
            key_up('down')
        # Wait for landing — too short causes double-jump
        adaptive_sleep(0.5, min_time=0.35, max_time=1.5)

    # =====================================================================
    # Adjust state management
    # =====================================================================

    def _init_adjust_state(self):
        """Initialize transient state for a single adjust execution."""
        self._counter = self.max_steps
        self._error = utils.distance(config.player_pos, self.target)
        self._threshold = settings.adjust_tolerance / self._SQRT2
        # MicroWalker self-calibrates its own deceleration/latency estimate
        # on construction (from shared cross-instance state) and manages its
        # own held-direction/edge-hit-count internally. Pass through this
        # subclass's own tuning constants so a command book overriding e.g.
        # _DECEL_TIME for a faster/slower class still takes effect.
        self._walker = MicroWalker(
            log=self._log,
            decel_time=self._DECEL_TIME,
            decel_calibration_alpha=self._DECEL_CALIBRATION_ALPHA,
            margin_velocity_scale=self._MARGIN_VELOCITY_SCALE,
            position_latency=self._POSITION_LATENCY,
        )
        self._edge_hits = 0
        self._y_settled = False
        self._y_recovery_attempts = 0
        self._max_y_recovery = 3
        self._y_sign_flips = 0
        self._edge_fall_direction = None
        self._last_walk_direction = None
        self._direction_reversals = 0
        self._consecutive_stuck = 0
        self._vertical_dismount_attempts = 0
        self._consecutive_rope_failures = 0
        self._rope_search_walks = 0
        self._rope_search_pending = False
        self._total_rope_failures = 0
        self._did_post_rope_x = False
        self._rope_overshot = False
        self._y_drift_resets = 0
        self._x_walks = 0  # closed-loop walker calls this adjust

    def _evaluate_x_needs_adjust(self, d_x):
        """Check if X needs adjustment, accounting for minimap quantization dead-band."""
        if abs(d_x) < self._DEAD_BAND:
            return False
        return abs(d_x) > settings.adjust_tolerance

    def _should_defer_x_for_rope(self, d_x, d_y):
        """Check if X adjustment should be deferred to let rope retry from displaced position."""
        return (
            0 < self._consecutive_rope_failures < self._MAX_ROPE_RETRIES
            and not self._y_settled
            and abs(d_y) > self._MIN_Y_MOVEMENT
            and abs(d_x) < self._SHORT_DISTANCE
        )

    # =====================================================================
    # Priority handlers — each returns 'done', 'continue', or 'break'
    # =====================================================================

    def _handle_y_recovery(self, d_x, d_y):
        """
        Priority 1: Recover Y position after falling off an edge.

        Takes precedence over X adjustment to break the fall loop pattern:
        walk -> fall -> walk -> fall -> abort.
        """
        self._y_recovery_attempts += 1

        # If we've tried Y recovery too many times, accept current position
        if self._y_recovery_attempts > self._max_y_recovery:
            self._log(f"  ⚠ Y recovery limit reached ({self._y_recovery_attempts} attempts), "
                      "accepting current Y")
            remaining_y_error = abs(self.target[1] - config.player_pos[1])
            if remaining_y_error <= self._PLATFORM_Y_TOLERANCE:
                self._y_settled = True
                self._rope_overshot = False
            else:
                self._log(f"  → Y error still large ({remaining_y_error:.4f}), "
                          "will retry rope after X correction")
                self._y_settled = False
            self._edge_fall_direction = None
            self._edge_hits = 0
            self._y_recovery_attempts = 0
            return 'continue'

        # Too far from target X to rope — walk there first
        if d_y < 0 and abs(d_x) > settings.adjust_tolerance * self._ROPE_CLOSE_X_THRESHOLD:
            self._log(f"  ⊘ Too far from target X ({abs(d_x):.4f}) to rope, walking to target X first")
            self._edge_fall_direction = None
            self._edge_hits = 0
            self._y_recovery_attempts = 0
            return 'continue'

        self._log(f"  ↻ Y recovery needed (fell {self._edge_fall_direction}, d_y={d_y:.4f})")
        moved_correct, new_d_y = self._do_vertical_move(d_y)
        self._counter -= 1

        if moved_correct and new_d_y <= self._PLATFORM_Y_TOLERANCE:
            self._log(f"  ✓ Y recovered (within {self._PLATFORM_Y_TOLERANCE:.3f} tolerance)")
            self._y_settled = True
            self._rope_overshot = False
            self._edge_fall_direction = None
            self._edge_hits = max(0, self._edge_hits - 1)
            self._y_recovery_attempts = 0

        # Reset oscillation tracking — pre-rope and post-rope X corrections are independent
        self._direction_reversals = 0
        self._last_walk_direction = None
        return 'done'

    def _closed_loop_x_done(self, d_x):
        """With the closed-loop walker, X is settled after its ARRIVED: walk again only
        once, and only if X has since been pushed beyond the retry band."""
        if not closed_loop.enabled() or self._x_walks == 0:
            return False
        if self._x_walks >= self._CLOSED_LOOP_MAX_X_WALKS:
            return True
        return abs(d_x) <= self._DEAD_BAND * self._CLOSED_LOOP_RETRY_FACTOR

    def _handle_x_adjustment(self, d_x, d_y, direction, y_needs_adjust):
        """
        Priority 2: Adjust X (horizontal) position.

        Includes oscillation detection, edge fall handling, stuck detection
        with vertical dismount fallback. With the closed-loop walker the walker
        owns X convergence (no oscillation guard, no extra x-stable wait).
        """
        if closed_loop.enabled():
            walk_result = self._micro_walk(direction, self.target[0])
            self._counter -= 1
            self._x_walks += 1
            self._last_walk_direction = direction
            self._consecutive_rope_failures = 0
            return self._after_x_walk(walk_result, direction, settle=False)
        # Oscillation detection: accept early when error is near dead-band
        if self._last_walk_direction is not None and direction != self._last_walk_direction:
            if abs(d_x) < settings.adjust_tolerance * 2:
                self._direction_reversals += 1
                # Phase 3.4: On first reversal, accept if error is within 2x dead-band.
                # Correction walks at sub-pixel distances always overshoot, so skip them.
                if self._direction_reversals >= 2 or abs(d_x) < self._DEAD_BAND * 2:
                    self._log(f"  ⊘ Oscillation detected ({self._direction_reversals} reversals, "
                              f"error {abs(d_x):.4f}), accepting X position")
                    if y_needs_adjust:
                        self._log("  → Proceeding to Y adjustment despite X oscillation")
                        self._direction_reversals = 0
                        self._last_walk_direction = None
                        return 'continue'
                    else:
                        return 'break'
                else:
                    self._log(f"  → Correction walk allowed (reversal "
                              f"{self._direction_reversals}/2, error {abs(d_x):.4f})")
        else:
            self._direction_reversals = 0

        walk_result = self._micro_walk(direction, self.target[0])
        self._counter -= 1
        self._last_walk_direction = direction
        self._consecutive_rope_failures = 0
        return self._after_x_walk(walk_result, direction, settle=True)

    def _after_x_walk(self, walk_result, direction, settle):
        """Edge / stuck / done handling after an X walk. SETTLE waits for X to stop
        (the legacy walker releases mid-coast; the closed-loop walker already waited)."""
        if walk_result == self._WALK_FAILED:
            return 'done'  # not OK: no reset of the stuck/edge counters, X is re-checked next step
        if walk_result == self._WALK_EDGE:
            self._edge_hits += 1
            self._y_settled = False
            self._edge_fall_direction = direction
            self._consecutive_stuck = 0
            if self._edge_hits >= 3:
                self._log(f"  ✗ Too many edge hits ({self._edge_hits}), aborting adjust")
                return 'break'
        elif walk_result == self._WALK_STUCK:
            self._consecutive_stuck += 1
            if self._consecutive_stuck >= self._MAX_CONSECUTIVE_STUCK:
                # Try vertical dismount if stuck on rope/ladder
                d_y_current = self.target[1] - config.player_pos[1]
                can_try_vertical = (
                    not self._y_settled
                    and abs(d_y_current) > max(self._threshold, self._MIN_Y_MOVEMENT)
                    and self._vertical_dismount_attempts < self._MAX_VERTICAL_DISMOUNTS
                )
                if can_try_vertical:
                    self._vertical_dismount_attempts += 1
                    self._log(f"  ⚠ Stuck horizontally {self._consecutive_stuck}×, on ladder/rope? "
                              f"Trying vertical dismount {self._vertical_dismount_attempts}/"
                              f"{self._MAX_VERTICAL_DISMOUNTS} (d_y={d_y_current:.4f})")
                    moved_correct, new_d_y = self._do_vertical_move(d_y_current)
                    self._counter -= 1
                    self._consecutive_stuck = 0
                    if moved_correct and new_d_y <= self._PLATFORM_Y_TOLERANCE:
                        self._y_settled = True
                        self._rope_overshot = False
                    self._direction_reversals = 0
                    self._last_walk_direction = None
                else:
                    self._log(f"  ✗ Stuck {self._consecutive_stuck}× in a row, "
                              f"cannot reach target from this position")
                    return 'break'
        else:
            self._edge_hits = 0
            self._edge_fall_direction = None
            self._consecutive_stuck = 0
            self._y_recovery_attempts = 0
            if settle:
                self._wait_for_x_stable(max_checks=4, required_stable=2)

        return 'done'

    def _handle_y_adjustment(self, d_y):
        """
        Priority 3: Normal Y adjustment (rope up or jump down).

        Handles rope failures, rope search walks, vertical oscillation
        detection, and post-rope X correction.
        """
        pre_rope_pos = config.player_pos
        moved_correct, new_d_y = self._do_vertical_move(d_y)
        self._counter -= 1

        post_error = utils.distance(config.player_pos, self.target)
        pre_error = utils.distance(pre_rope_pos, self.target)
        if post_error > pre_error * 2 and post_error > 0.15:
            self._log(f"  ⚠ Teleported to wrong location "
                      f"(error {pre_error:.4f} → {post_error:.4f}), aborting adjust")
            return 'break'

        post_rope_y = config.player_pos[1]
        pre_rope_y = pre_rope_pos[1]
        if abs(post_rope_y - pre_rope_y) < 0.003:
            self._consecutive_rope_failures += 1
            self._total_rope_failures += 1
            self._log(f"  ⚠ Rope failed at X={config.player_pos[0]:.3f} (Y unchanged), "
                      f"will retry from displaced position "
                      f"({self._consecutive_rope_failures}/{self._MAX_ROPE_RETRIES})")

            # Total failure limit: give up on Y entirely
            if self._total_rope_failures >= self._MAX_TOTAL_ROPE_FAILURES:
                self._log(f"  ✗ Rope failed {self._total_rope_failures}× total, "
                          f"accepting current Y position")
                self._y_settled = True
                self._rope_overshot = False
                return 'done'

            # Search wider for a valid rope position using layout data
            if (self._consecutive_rope_failures >= self._MAX_ROPE_RETRIES
                    and self._rope_search_walks < self._MAX_ROPE_SEARCH_WALKS):
                search_x = self._find_rope_search_x()
                if search_x is not None and abs(search_x - config.player_pos[0]) > settings.adjust_tolerance:
                    walk_dir = 'left' if search_x < config.player_pos[0] else 'right'
                    self._log(f"  ⊘ Rope failed {self._MAX_ROPE_RETRIES}× in region "
                              f"X≈{config.player_pos[0]:.3f}, searching wider → "
                              f"walk {walk_dir} to X={search_x:.3f}")
                    # Walk in multiple segments to cover longer distances
                    # (single _micro_walk caps at ~0.1 per call)
                    for _seg in range(self._MAX_SEARCH_WALK_SEGMENTS):
                        if abs(config.player_pos[0] - search_x) <= settings.adjust_tolerance * 2:
                            break
                        walk_result = self._micro_walk(walk_dir, search_x)
                        self._counter -= 1
                        if walk_result != self._WALK_OK or self._counter <= 1:
                            break
                    self._rope_search_walks += 1
                    self._rope_search_pending = True
                self._consecutive_rope_failures = 0
                return 'continue'
            elif self._consecutive_rope_failures >= self._MAX_ROPE_RETRIES:
                # All search walks exhausted, retries still failing
                self._log(f"  ✗ Rope search walks exhausted "
                          f"({self._rope_search_walks}/{self._MAX_ROPE_SEARCH_WALKS}), "
                          f"accepting current Y position")
                self._y_settled = True
                self._rope_overshot = False
                self._consecutive_rope_failures = 0
                return 'done'
        else:
            self._consecutive_rope_failures = 0
            self._rope_search_pending = False

        # Evaluate Y result
        if moved_correct and new_d_y <= self._PLATFORM_Y_TOLERANCE:
            self._log(f"  ✓ Platform Y accepted (within {self._PLATFORM_Y_TOLERANCE:.3f} tolerance)")
            self._y_settled = True
            self._rope_overshot = False
        elif moved_correct:
            self._check_y_oscillation(d_y, new_d_y)

        # Reset oscillation tracking — rope/drop displaces X
        self._direction_reversals = 0
        self._last_walk_direction = None

        # Post-rope X correction
        self._post_rope_x_correction()
        self._did_post_rope_x = True
        return 'done'

    def _check_y_oscillation(self, d_y, new_d_y):
        """Detect vertical oscillation and accept Y when oscillation is proven."""
        new_d_y_signed = self.target[1] - config.player_pos[1]
        if d_y * new_d_y_signed < 0:
            self._y_sign_flips += 1
            # Rope overshot past target — defer X walks until Y is recovered
            # to avoid edge falls on the wrong platform
            if new_d_y > self._PLATFORM_Y_TOLERANCE:
                self._rope_overshot = True
            if self._y_sign_flips == 1 and new_d_y <= self._PLATFORM_Y_TOLERANCE:
                self._log(f"  ✓ Y overshoot accepted "
                          f"(error {new_d_y:.4f} < {self._PLATFORM_Y_TOLERANCE:.3f})")
                self._y_settled = True
                self._rope_overshot = False
            elif self._y_sign_flips >= 2:
                relaxed_tol = self._PLATFORM_Y_TOLERANCE * self._RELAXED_Y_MULTIPLIER
                if new_d_y <= relaxed_tol:
                    self._log(f"  ✓ Y overshoot accepted (error {new_d_y:.4f} < relaxed {relaxed_tol:.4f})")
                    self._y_settled = True
                    self._rope_overshot = False
                elif self._y_sign_flips >= 3:
                    self._log(f"  ⊘ Y oscillation ({self._y_sign_flips} overshoots), "
                              f"accepting position (error {new_d_y:.4f})")
                    self._y_settled = True
                    self._rope_overshot = False

    def _post_rope_x_correction(self):
        """After vertical movement, re-check X and correct if needed."""
        d_x = self.target[0] - config.player_pos[0]
        d_y_after_rope = abs(self.target[1] - config.player_pos[1])
        post_rope_x_threshold = settings.adjust_tolerance * 2

        if (abs(d_x) > post_rope_x_threshold and self._counter > 0
                and d_y_after_rope < self._PLATFORM_Y_TOLERANCE):
            # Brief settle after rope disconnect before first X walk.
            # Game may still be processing rope animation; without this
            # the first direction key often fails to register.
            time.sleep(0.03)
            direction = 'left' if d_x < 0 else 'right'
            walk_result = self._micro_walk(direction, self.target[0])
            self._counter -= 1
            if walk_result == self._WALK_EDGE:
                self._edge_hits += 1
                self._y_settled = False
                self._edge_fall_direction = direction
            else:
                self._edge_fall_direction = None
        elif abs(d_x) > self._threshold:
            if d_y_after_rope >= self._PLATFORM_Y_TOLERANCE:
                reason = f"wrong platform (Y error {d_y_after_rope:.4f})"
            elif self._counter <= 0:
                reason = "no steps remaining"
            else:
                reason = f"error {abs(d_x):.4f} below 2×tolerance"
            self._log(f"  ⊘ Skipping post-rope X adjust ({reason})")

    def _finalize_adjust(self):
        """Release keys, wait for deceleration, and log final position."""
        # ALWAYS release direction key when adjust completes (success or error)
        self._release_direction()
        # Wait for character to fully decelerate after last walk.
        # Without this, residual game momentum causes ~0.01 drift
        # during the first command after Adjust.
        self._wait_for_x_stable(max_checks=10, required_stable=3)

        final_error = utils.distance(config.player_pos, self.target)
        # X within the dead band (sub-pixel noise below it cannot be corrected)
        # and Y on the target platform; judged apart, as they are adjusted apart.
        x_error = abs(self.target[0] - config.player_pos[0])
        y_error = abs(self.target[1] - config.player_pos[1])
        success = x_error <= self._DEAD_BAND and y_error <= self._PLATFORM_Y_TOLERANCE
        status = '✓' if success else '✗'
        final_str = f"({config.player_pos[0]:.3f}, {config.player_pos[1]:.3f})"
        steps_used = self.max_steps - self._counter
        print(f"[Adjust] {status} Final: {final_str}, Error: {final_error:.4f} "
              f"(x {x_error:.4f}, y {y_error:.4f}), Steps: {steps_used}/{self.max_steps}")

        # Movement telemetry — end
        movement_state.end(success, final_error)

    def _determine_phase_and_action(self, d_x, d_y, x_direction, y_needs_adjust, x_deferred_for_y,
                                     y_recovery_needed):
        """Compute the telemetry phase label and dispatch action together.

        Previously main() derived the phase string and the handler dispatch
        from two separately-written condition chains that looked almost but
        not exactly the same — the dispatch's x-adjustment branch checks
        additional deferral conditions (_rope_search_pending,
        _should_defer_x_for_rope, _did_post_rope_x) that the old phase
        string didn't, so telemetry could report phase='x_walk' on an
        iteration where the dispatcher actually ran _handle_y_adjustment
        instead. Computing both from the same condition set here fixes that
        without changing which handler actually runs (the dispatch
        conditions below are exactly what main()'s dispatch used before).

        Returns:
            (phase, action) where action is one of
            'y_recovery'/'x_adjustment'/'y_adjustment'/None (None means the
            loop should break — target reached or nothing left to do).
        """
        if y_recovery_needed and not self._y_settled:
            return 'y_recovery', 'y_recovery'

        x_ready = (self._evaluate_x_needs_adjust(d_x)
                   and not self._closed_loop_x_done(d_x)
                   and not self._rope_search_pending
                   and not self._should_defer_x_for_rope(d_x, d_y)
                   and not self._did_post_rope_x
                   and not x_deferred_for_y)
        if x_ready:
            return 'x_walk', 'x_adjustment'

        if abs(d_y) > max(self._threshold, self._MIN_Y_MOVEMENT) and not self._y_settled:
            return ('y_rope' if d_y < 0 else 'y_drop'), 'y_adjustment'

        return 'settling', None

    # =====================================================================
    # Main orchestrator
    # =====================================================================

    def main(self):
        self._init_adjust_state()

        target_str = f"({self.target[0]:.3f}, {self.target[1]:.3f})"
        current_str = f"({config.player_pos[0]:.3f}, {config.player_pos[1]:.3f})"
        print(f"[Adjust] Target: {target_str}, Current: {current_str}, Error: {self._error:.4f}")

        # Movement telemetry — start
        movement_state.start('adjust', self.target, max_steps=self.max_steps)

        # Wait for character to land/stabilize before reading position.
        # Skip the long settle_time when Y is already on the target platform
        # to avoid momentum drift away from an already-good position.
        y_error = abs(self.target[1] - config.player_pos[1])
        entry_settle = 0.03 if y_error < self._PLATFORM_Y_TOLERANCE else 0.15
        wait_for_y_stable(poll_interval=0.04, threshold=0.003,
                          required_stable=3, max_checks=15,
                          settle_time=entry_settle)

        # Refresh error from stabilized position — pre-stabilization reading
        # is stale when Move's rope/flash jump already landed at target
        self._error = utils.distance(config.player_pos, self.target)
        if self._error <= settings.adjust_tolerance:
            self._log(f"  Already at target after stabilization (error {self._error:.4f}), skipping adjust")
            self._finalize_adjust()
            return

        try:
            while (config.state_manager.state == BotState.ENABLED
                   and self._counter > 0
                   and self._error > settings.adjust_tolerance):
                # Phase 3.1: Dead-band early exit — errors below the minimap
                # pixel quantum cannot be corrected. Attempting to fix them
                # causes oscillation (overshoot → reverse → overshoot).
                if self._error <= self._DEAD_BAND:
                    self._log(f"  ✓ Within dead-band ({self._error:.4f} <= {self._DEAD_BAND:.4f}), accepting")
                    break

                d_x = self.target[0] - config.player_pos[0]
                d_y = self.target[1] - config.player_pos[1]

                y_needs_adjust = abs(d_y) > max(self._threshold, self._MIN_Y_MOVEMENT) and not self._y_settled
                x_needs_adjust = self._evaluate_x_needs_adjust(d_x)
                x_direction = 'left' if d_x < 0 else 'right'
                y_recovery_needed = (self._edge_hits > 0
                                     and abs(d_y) > self._threshold
                                     and x_direction == self._edge_fall_direction)

                # Y drift detection: character slid off platform after Y was settled
                if (self._y_settled
                        and abs(d_y) > self._PLATFORM_Y_TOLERANCE
                        and self._y_drift_resets < self._MAX_Y_DRIFT_RESETS):
                    self._y_drift_resets += 1
                    self._log(f"  ⚠ Y drifted after settling (error {abs(d_y):.4f}), re-evaluating Y")
                    self._y_settled = False
                    y_needs_adjust = abs(d_y) > max(self._threshold, self._MIN_Y_MOVEMENT)

                # Clear rope_overshot if Y no longer needs adjustment
                if self._rope_overshot and not y_needs_adjust:
                    self._rope_overshot = False

                # Defer X when Y needs significant adjustment and either:
                # - X is close enough to rope from current position (rope first)
                # - Rope overshot past target (avoid edge falls on wrong platform)
                rope_close_x = abs(d_x) <= settings.adjust_tolerance * self._ROPE_CLOSE_X_THRESHOLD
                x_deferred_for_y = (
                    y_needs_adjust
                    and (rope_close_x or self._rope_overshot)
                )

                step_num = self.max_steps - self._counter + 1
                self._log(f"  Step {step_num}: "
                          f"pos=({config.player_pos[0]:.3f}, {config.player_pos[1]:.3f}), "
                          f"d_x={d_x:.4f}, d_y={d_y:.4f}, x_needs={x_needs_adjust}, "
                          f"y_settled={self._y_settled}, edge_hits={self._edge_hits}, "
                          f"y_recovery={y_recovery_needed}")

                # Determine phase (telemetry) and action (dispatch) together
                # so they can never disagree about what's actually running.
                _phase, _action = self._determine_phase_and_action(
                    d_x, d_y, x_direction, y_needs_adjust, x_deferred_for_y, y_recovery_needed)
                movement_state.update_step(
                    step=step_num, phase=_phase,
                    error=self._error, d_x=d_x, d_y=d_y,
                    flags={
                        'y_settled': self._y_settled,
                        'edge_hits': self._edge_hits,
                        'oscillation_count': self._y_sign_flips,
                        'stuck_count': self._consecutive_stuck,
                        'reversals': self._direction_reversals,
                    },
                )

                if _action == 'y_recovery':
                    result = self._handle_y_recovery(d_x, d_y)
                elif _action == 'x_adjustment':
                    result = self._handle_x_adjustment(d_x, d_y, x_direction, y_needs_adjust)
                elif _action == 'y_adjustment':
                    result = self._handle_y_adjustment(d_y)
                else:
                    break

                if result == 'break':
                    break
                if result == 'continue':
                    continue

                # Clear post-rope X flag after one full iteration
                self._did_post_rope_x = False

                time.sleep(timing.get('position_update'))
                self._error = utils.distance(config.player_pos, self.target)
        finally:
            self._finalize_adjust()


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
