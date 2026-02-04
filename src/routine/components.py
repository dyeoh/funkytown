"""A collection of classes used to execute a Routine."""

import math
import time
from src.common import config, settings, utils
from src.common.bot_state import BotState
from src.common.vkeys import key_down, key_up, press
from src.common.timing import timing, adaptive_sleep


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
            self.kwargs.pop('__class__')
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

    def __init__(self, *args):
        super().__init__(*args)
        self.id = self.__class__.__name__

    def __str__(self):
        variables = self.__dict__
        result = '    ' + self.id
        if len(variables) - 1 > 0:
            result += ':'
        for key, value in variables.items():
            if key != 'id':
                result += f'\n        {key}={value}'
        return result


class Move(Command):
    """Moves to a given position using the shortest path based on the current Layout."""

    def __init__(self, x, y, max_steps=15):
        super().__init__(locals())
        self.target = (float(x), float(y))
        self.max_steps = settings.validate_nonnegative_int(max_steps)
        self.prev_direction = ''

    def _new_direction(self, new):
        key_down(new)
        if self.prev_direction and self.prev_direction != new:
            key_up(self.prev_direction)
        self.prev_direction = new

    def main(self):
        counter = self.max_steps
        path = config.layout.shortest_path(config.player_pos, self.target)
        for i, point in enumerate(path):
            toggle = True
            self.prev_direction = ''
            local_error = utils.distance(config.player_pos, point)
            global_error = utils.distance(config.player_pos, self.target)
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
                        self._new_direction(key)
                        step(key, point)
                        if settings.record_layout:
                            config.layout.add(*config.player_pos)
                        counter -= 1
                        if i < len(path) - 1:
                            # Adaptive timing for movement pauses
                            adaptive_sleep(0.1, min_time=0.05, max_time=0.3)
                else:
                    d_y = point[1] - config.player_pos[1]
                    if abs(d_y) > settings.move_tolerance / math.sqrt(2):
                        if d_y < 0:
                            key = 'up'
                        else:
                            key = 'down'
                        self._new_direction(key)
                        step(key, point)
                        if settings.record_layout:
                            config.layout.add(*config.player_pos)
                        counter -= 1
                        if i < len(path) - 1:
                            # Shorter pause for vertical movement
                            adaptive_sleep(0.03, min_time=0.02, max_time=0.1)
                local_error = utils.distance(config.player_pos, point)
                global_error = utils.distance(config.player_pos, self.target)
                toggle = not toggle
            if self.prev_direction:
                key_up(self.prev_direction)


class Adjust(Command):
    """
    Fine-tunes player position using small movements.
    Uses adaptive timing to handle both fast systems and laggy VMs.
    
    Features:
    - Edge detection: Stops immediately if Y position changes (fell off platform)
    - Deceleration: Uses shorter steps when close to target
    - Acceleration compensation: Accounts for character momentum
    
    Command books can override:
    - _move_up(): How to move upward (rope, teleport, etc.)
    - _move_down(): How to move downward (drop, teleport, etc.)
    """

    def __init__(self, x, y, max_steps=8):
        super().__init__(locals())
        self.target = (float(x), float(y))
        self.max_steps = settings.validate_nonnegative_int(max_steps)

    def _wait_for_position_update(self, last_pos, timeout=None):
        """
        Wait until position changes or timeout.
        Uses adaptive timeout based on system performance.
        Returns True if position changed, False if timed out.
        """
        if timeout is None:
            timeout = timing.get('position_update') * 20  # Scale with system speed
            timeout = max(0.3, min(1.0, timeout))
        
        poll_interval = timing.get('position_update')
        start = time.time()
        while time.time() - start < timeout:
            if config.player_pos != last_pos:
                return True
            time.sleep(poll_interval)
        return False

    # Learned walk speed (normalized units per second) - calibrated over time
    _walk_speed = 0.15  # Default estimate, updated during runtime
    
    # Edge safety margin - stop this far from where we detect edge risk
    _edge_safety_margin = 0.008

    def _micro_walk(self, direction, target_x):
        """
        Precision walking with edge awareness and deceleration.
        
        Uses a three-phase approach:
        - Phase 1: Smooth hold for ~50% of distance (far from target)
        - Phase 2: Tap-and-check for next ~40% (approaching)
        - Phase 3: Micro-taps for final ~10% (precision finish)
        
        Edge detection: Immediately stops if Y position changes significantly,
        indicating the character fell or jumped off the platform.
        """
        threshold = settings.adjust_tolerance / math.sqrt(2)
        start_x = config.player_pos[0]
        start_y = config.player_pos[1]
        distance = abs(target_x - start_x)
        
        # Define distance thresholds for each phase
        SMOOTH_THRESHOLD = 0.05    # Use smooth phase only if > this distance
        TAP_THRESHOLD = 0.025      # Use tap phase if > this distance
        MICRO_THRESHOLD = threshold  # Use micro-taps if <= tap threshold
        
        # Edge detection threshold - if Y changes by this much, we fell
        EDGE_Y_THRESHOLD = 0.012
        
        def check_edge():
            """Returns True if we've fallen off an edge."""
            return abs(config.player_pos[1] - start_y) > EDGE_Y_THRESHOLD
        
        # =================================================================
        # PHASE 1: Smooth hold for bulk movement (only if far enough)
        # Stop at 50% to leave room for deceleration
        # =================================================================
        if distance > SMOOTH_THRESHOLD:
            smooth_distance = distance * 0.50  # Only cover 50% in smooth phase
            estimated_time = smooth_distance / Adjust._walk_speed
            estimated_time = max(0.03, min(0.8, estimated_time))
            
            key_down(direction)
            
            # Poll during smooth phase for early edge detection
            poll_count = int(estimated_time / 0.015)  # Poll every 15ms
            for _ in range(max(1, poll_count)):
                time.sleep(0.015)
                if check_edge():
                    key_up(direction)
                    print(f"  ⚠ Edge detected during smooth phase!")
                    return
            
            key_up(direction)
            time.sleep(0.015)  # Brief pause for position update
            
            # Update speed estimate from smooth phase
            phase1_end_x = config.player_pos[0]
            phase1_distance = abs(phase1_end_x - start_x)
            actual_time = poll_count * 0.015
            if phase1_distance > 0.005 and actual_time > 0.02:
                measured_speed = phase1_distance / actual_time
                # Weighted average with more weight on recent measurements
                Adjust._walk_speed = Adjust._walk_speed * 0.7 + measured_speed * 0.3
                Adjust._walk_speed = max(0.08, min(0.35, Adjust._walk_speed))
        
        # =================================================================
        # PHASE 2: Tap-and-check for controlled approach
        # Short taps with position checking between each
        # =================================================================
        current_x = config.player_pos[0]
        d_x = target_x - current_x
        remaining = abs(d_x)
        
        while remaining > TAP_THRESHOLD:
            # Verify direction is still correct (in case we overshot)
            if (direction == 'left' and d_x > 0) or (direction == 'right' and d_x < 0):
                break  # We've passed the target
            
            # Calculate tap duration based on remaining distance
            # Shorter taps as we get closer
            tap_time = min(0.06, remaining / Adjust._walk_speed * 0.4)
            tap_time = max(0.025, tap_time)
            
            key_down(direction)
            time.sleep(tap_time)
            key_up(direction)
            time.sleep(0.02)  # Let position update
            
            # Check for edge
            if check_edge():
                print(f"  ⚠ Edge detected during tap phase!")
                return
            
            # Update remaining distance
            current_x = config.player_pos[0]
            d_x = target_x - current_x
            remaining = abs(d_x)
        
        # =================================================================
        # PHASE 3: Micro-taps for precision finish
        # Very short taps with immediate position feedback
        # =================================================================
        micro_attempts = 0
        max_micro_attempts = 15  # Prevent infinite loop
        
        while remaining > threshold and micro_attempts < max_micro_attempts:
            # Verify direction
            if (direction == 'left' and d_x > 0) or (direction == 'right' and d_x < 0):
                break
            
            # Very short tap - just enough to move a tiny bit
            micro_time = 0.012 + (remaining * 0.5)  # Scale with distance
            micro_time = max(0.010, min(0.030, micro_time))
            
            key_down(direction)
            time.sleep(micro_time)
            key_up(direction)
            time.sleep(0.015)
            
            # Check for edge
            if check_edge():
                print(f"  ⚠ Edge detected during micro phase!")
                return
            
            current_x = config.player_pos[0]
            d_x = target_x - current_x
            remaining = abs(d_x)
            micro_attempts += 1
        
        end_x = config.player_pos[0]
        actual_distance = abs(end_x - start_x)
        print(f"  Walk {direction}: {start_x:.4f} → {end_x:.4f} (Δ{actual_distance:.4f})")

    def _move_up(self):
        """
        Move upward. Override in command book for class-specific movement.
        Default: down-jump (does nothing useful, should be overridden)
        """
        press('space', 1)
        adaptive_sleep(0.3, min_time=0.2, max_time=0.8)

    def _move_down(self):
        """
        Move downward. Override in command book for class-specific movement.
        Default: down-jump off platform
        """
        key_down('down')
        time.sleep(timing.get('input_registration'))
        press('space', 3, down_time=0.1)
        key_up('down')
        adaptive_sleep(0.2, min_time=0.1, max_time=0.5)

    def main(self):
        counter = self.max_steps
        error = utils.distance(config.player_pos, self.target)
        threshold = settings.adjust_tolerance / math.sqrt(2)
        
        print(f"[Adjust] Target: {self.target}, Current: {config.player_pos}, Error: {error:.4f}")
        
        # Wait for initial position to be accurate
        time.sleep(timing.get('input_registration'))
        
        while config.state_manager.state == BotState.ENABLED and counter > 0 and error > settings.adjust_tolerance:
            d_x = self.target[0] - config.player_pos[0]
            d_y = self.target[1] - config.player_pos[1]
            
            # PRIORITY 1: Always adjust X (horizontal) first before vertical
            # This ensures we walk to the rune's X position before using rope/teleport
            if abs(d_x) > threshold:
                direction = 'left' if d_x < 0 else 'right'
                self._micro_walk(direction, self.target[0])
                counter -= 1
            # PRIORITY 2: Only adjust Y (vertical) when X is already within tolerance
            elif abs(d_y) > threshold:
                last_pos = config.player_pos
                print(f"  Teleport {'↑' if d_y < 0 else '↓'}: {last_pos[1]:.4f}", end='')
                if d_y < 0:
                    self._move_up()
                    # Adaptive wait for vertical movement
                    self._wait_for_position_update(last_pos)
                    adaptive_sleep(0.15, min_time=0.1, max_time=0.4)
                else:
                    self._move_down()
                    self._wait_for_position_update(last_pos, timeout=timing.get('position_update') * 30)
                    adaptive_sleep(0.08, min_time=0.05, max_time=0.2)
                counter -= 1
                print(f" → {config.player_pos[1]:.4f}")
                
                # After vertical movement (especially teleport), re-check X position
                # Teleports can cause horizontal displacement, so we need to correct X again
                d_x = self.target[0] - config.player_pos[0]
                if abs(d_x) > threshold and counter > 0:
                    direction = 'left' if d_x < 0 else 'right'
                    self._micro_walk(direction, self.target[0])
                    counter -= 1
            else:
                # Both X and Y are within tolerance, we're done
                break
            
            # Brief pause to let position update - adaptive
            time.sleep(timing.get('position_update'))
            error = utils.distance(config.player_pos, self.target)
        
        final_error = utils.distance(config.player_pos, self.target)
        status = '✓' if final_error <= settings.adjust_tolerance else '✗'
        print(f"[Adjust] {status} Final: {config.player_pos}, Error: {final_error:.4f}, Steps: {self.max_steps - counter}/{self.max_steps}")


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

    def __init__(self, duration):
        super().__init__(locals())
        self.duration = float(duration)

    def main(self):
        time.sleep(self.duration)


class Walk(Command):
    """Walks in the given direction for a set amount of time."""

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

    def main(self):
        print("\n[!] 'Buff' command not implemented in current command book, aborting process.")
        config.state_manager.set_state(BotState.IDLE)
