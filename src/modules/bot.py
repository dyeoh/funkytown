"""An interpreter that reads and executes user-created routines."""

import ctypes
import os
import threading
import time
import winsound
from random import gauss, uniform

import cv2
import interception

from src.command_book.command_book import CommandBook
from src.command_book.constants import ADJUST_COMMAND, MOVE_COMMAND
from src.common import config, utils
from src.common.bot_state import BotState
from src.common.interfaces import Configurable
from src.common.timing import adaptive_sleep, timing
from src.common.vkeys import (
    press,
    release_all_keys,
    release_all_mobbing_keys,
    restore_all_mobbing_keys,
)
from src.modules import rune_solver
from src.modules.consumables import ConsumableManager
from src.modules.rune_solver import solve_rune
from src.routine.components import Point
from src.routine.routine import Routine

user32 = ctypes.windll.user32
user32.SetProcessDPIAware()


# The rune's buff icon
RUNE_BUFF_TEMPLATE = cv2.imread('assets/detection/buffs/rune_buff.jpg', 0)

# Y offset below the rune buff icon to park the cursor, in reference-client
# pixels (1366x768). Scaled to the live client via utils.scale_offset().
_RUNE_BUFF_CURSOR_DY = 75

MENU_ICON = cv2.imread('assets/ui/game/quickslot/menu_icon.png', 0)
MENU_CHARACTER_HEADER = cv2.imread('assets/ui/menu/character_header.png', 0)




class Bot(Configurable):
    """A class that interprets and executes user-defined routines."""

    DEFAULT_CONFIG = {
        'Interact': 'g',
        'Feed pet': '\\',
        'Change Channel': '`'
    }

    # Routine element failures tolerated before the bot stops itself
    MAX_CONSECUTIVE_FAILURES = 3

    def __init__(self):
        """Loads a user-defined routine on start up and initializes this Bot's main thread."""

        super().__init__('keybindings')
        config.bot = self

        self.rune_active = False
        self.rune_pos = (0, 0)
        self.rune_closest_pos = (0, 0)      # Location of the Point closest to rune
        self.command_book = None            # CommandBook instance
        self.command_book_path = None       # Path of the loaded command book
        self.reload_requested = False       # Consumed by _main at loop boundary
        self.pending_content = None         # (command book, routine) paths to load there
        self.consumables = ConsumableManager()
        config.consumables = self.consumables

        config.routine = Routine()

        self.ready = False
        self.thread = threading.Thread(target=self._main)
        self.thread.daemon = True

    def start(self):
        """
        Starts this Bot object's thread.
        :return:    None
        """

        print('\n[~] Started main bot loop')
        rune_solver.preload()
        self.thread.start()

    def _main(self):
        """
        The main body of Bot that executes the user's routine.
        :return:    None
        """

        self.ready = True
        config.listener.enabled = True
        last_fed = time.time()
        consecutive_failures = 0
        while True:
            # Consume reload requests here so routine/command book swaps
            # never race a mid-iteration element.execute() on this thread.
            if self.reload_requested:
                self.reload_requested = False
                self._reload_content()
            if self.pending_content is not None:
                command_book_path, routine_path = self.pending_content
                self.pending_content = None
                self._reload_content(command_book_path, routine_path)

            if config.state_manager.can_run_routine() and len(config.routine) > 0:
                # Check if ardent should run before continuing routine
                auto_settings = config.gui.settings.auto
                auto_ardent = auto_settings.auto_ardent.get()
                if auto_ardent and config.ardent and config.ardent.should_visit():
                    print("[Bot] Pausing routine for ardent visit")
                    config.ardent.visit_ardent()
                    print("[Bot] Resuming routine after ardent visit")
                    continue  # Re-check state before running routine

                # Buffs, then consumables (mobbing keys released for duration).
                # The class's own buffs go first: the owner's order (2026-12-25).
                release_all_mobbing_keys()
                self.command_book.buff.main()
                self.consumables.check_and_apply()
                restore_all_mobbing_keys()
                pet_settings = config.gui.settings.pets
                auto_feed = pet_settings.auto_feed.get()
                num_pets = pet_settings.num_pets.get()
                now = time.time()
                if auto_feed and now - last_fed > 600 / num_pets:
                    press(self.config['Feed pet'], 1)
                    last_fed = now

                # Highlight the current Point
                config.gui.view.routine.select(config.routine.index)
                config.gui.view.details.display_info(config.routine.index)

                # Execute next Point in the routine
                if config.routine.index >= len(config.routine):
                    config.routine.index = 0
                element = config.routine[config.routine.index]
                if self.rune_active and isinstance(element, Point) \
                        and element.location == self.rune_closest_pos:
                    release_all_mobbing_keys()
                    self._solve_rune()
                    restore_all_mobbing_keys()
                try:
                    element.execute()
                    consecutive_failures = 0
                except Exception:
                    import traceback
                    traceback.print_exc()
                    release_all_keys()
                    consecutive_failures += 1
                    if consecutive_failures >= self.MAX_CONSECUTIVE_FAILURES:
                        print(f'[Bot] {consecutive_failures} consecutive routine '
                              f'failures — stopping bot')
                        config.state_manager.set_state(BotState.IDLE)
                        consecutive_failures = 0
                        winsound.Beep(392, 500)     # G4 — audible failure stop
                config.routine.step()
            else:
                # Use adaptive sleep when idle to reduce CPU usage appropriately
                time.sleep(timing.get('position_update'))

    @utils.run_if_enabled
    def _solve_rune(self):
        """
        Moves to the position of the rune and solves the arrow-key puzzle.

        Positioning is fully handled by Adjust (edge detection, oscillation,
        Y tolerance, velocity-based stopping). This method just orchestrates:
        move → adjust → interact → solve.
        :return:        None
        """
        # Enable detailed adjust logging during rune solving
        original_debug = getattr(config, 'debug_adjust', False)
        config.debug_adjust = True

        move = self.command_book[MOVE_COMMAND]
        move(*self.rune_pos).execute()

        # Adaptive wait after move
        adaptive_sleep(0.3, min_time=0.2, max_time=0.6)

        adjust = self.command_book[ADJUST_COMMAND]

        print(f"[Rune] Target position: ({self.rune_pos[0]:.3f}, {self.rune_pos[1]:.3f})")

        # Single adjust attempt - Adjust handles all positioning logic internally
        # (edge detection, oscillation, Y tolerance, velocity-based stopping)
        adjust(*self.rune_pos).execute()
        time.sleep(0.05)  # Brief settle for position to update

        post_pos = config.player_pos
        x_error = abs(post_pos[0] - self.rune_pos[0])
        y_error = abs(post_pos[1] - self.rune_pos[1])
        error = utils.distance(post_pos, self.rune_pos)
        print(f"[Rune] Post-adjust: ({post_pos[0]:.3f}, {post_pos[1]:.3f}) | "
              f"X_err: {x_error:.4f}, Y_err: {y_error:.4f}, Total: {error:.4f}")

        # Only re-attempt if position is completely wrong (fell off map, landed far away)
        # Small errors are fine - Adjust already did its best within 8 steps
        MAJOR_ERROR = 0.05  # >5% screen distance = something went very wrong
        if error > MAJOR_ERROR:
            print(f"[Rune] ⚠ Position far off ({error:.4f}), moving back and retrying...")
            move(*self.rune_pos).execute()
            adaptive_sleep(0.3, min_time=0.2, max_time=0.5)
            adjust(*self.rune_pos).execute()
            time.sleep(0.05)
            post_pos = config.player_pos
            print(f"[Rune] Retry result: ({post_pos[0]:.3f}, {post_pos[1]:.3f})")

        # Release all keys and interact
        release_all_keys()
        print("Keys currently held: []")
        time.sleep(uniform(0.05, 0.10))  # Brief settle

        # Final position before interact
        final_pos = config.player_pos
        print(f"[Rune] Interacting at: ({final_pos[0]:.3f}, {final_pos[1]:.3f})")

        # Use proper interact timing - too short fails to register on edges
        # Human-like variance prevents detection
        interact_down = uniform(0.08, 0.12)
        press(self.config['Interact'], 1, down_time=interact_down)

        # Wait for rune activation animation to start
        time.sleep(uniform(0.15, 0.25))
        post_interact_pos = config.player_pos
        if post_interact_pos and final_pos:
            y_drift = abs(post_interact_pos[1] - final_pos[1])
            x_drift = abs(post_interact_pos[0] - final_pos[0])
            if y_drift > 0.03 or x_drift > 0.03:  # Significant movement after interact
                print(f"[Rune] ⚠ Position changed after interact: "
                      f"({post_interact_pos[0]:.3f}, {post_interact_pos[1]:.3f}) | "
                      f"Drift X: {x_drift:.4f}, Y: {y_drift:.4f}")
                if y_drift > 0.05:  # Fell during interact
                    print("[Rune] ⚠ Likely fell during interact, still attempting solve...")
            else:
                print("[Rune] ✓ Position stable after interact")

        print('\nSolving rune:')
        empty_count = 0  # Track consecutive empty results
        for attempt in range(3):    # Try up to 3 times to solve the rune
            # Wait a bit for rune UI to fully render (longer on first attempt)
            if attempt == 0:
                adaptive_sleep(0.5, min_time=0.3, max_time=0.8)
            else:
                adaptive_sleep(0.2, min_time=0.15, max_time=0.3)

            # Note: We don't check Y drift during solving anymore.
            # If we got here, interact was successful and rune UI should be showing.
            # Checking Y drift caused false aborts on edge platforms after teleport.

            directions = solve_rune()
            print(f'[Rune] Attempt {attempt + 1}: {directions}')

            # Track empty results - if we get 2 empties, rune UI probably never appeared
            if len(directions) == 0:
                empty_count += 1
                if empty_count >= 2:
                    print('[Rune] ⚠ No rune UI detected after 2 attempts, aborting')
                    self.rune_active = False
                    return
                print('[Rune] ⚠ Empty result (no arrows detected) - retrying...')
                continue

            # Must have exactly 4 directions - anything else is a false positive
            if len(directions) != 4:
                print(f'[Rune] ⚠ Got {len(directions)} directions, need exactly 4 - retrying...')
                continue

            # Validate directions are actual arrow keys (prevent garbage input)
            valid_arrows = {'up', 'down', 'left', 'right'}
            if not all(d in valid_arrows for d in directions):
                print('[Rune] ⚠ Invalid direction detected - retrying...')
                continue

            print('[Rune] Solution found, entering result')

            # Store position before arrow presses to detect accidental movement
            pre_solve_pos = config.player_pos

            for arrow in directions:
                # Human-like timing: use gaussian distribution for natural variance
                # Base down_time of 0.08-0.15s with variance to avoid detection
                down_time = max(0.06, gauss(0.11, 0.025))
                press(arrow, 1, down_time=down_time)
                # Variable delay between arrows (0.12-0.28s range, gaussian centered at 0.18s)
                # Humans have natural pauses between keypresses
                inter_key_delay = max(0.10, gauss(0.18, 0.04))
                time.sleep(inter_key_delay)

            # Check if we accidentally moved (arrow keys moved character instead of solving)
            post_solve_pos = config.player_pos
            if post_solve_pos:
                y_drift = abs(post_solve_pos[1] - pre_solve_pos[1])
                x_drift = abs(post_solve_pos[0] - pre_solve_pos[0])
                if y_drift > 0.03 or x_drift > 0.05:
                    print(f'[Rune] ⚠ Detected movement during solve (X: {x_drift:.3f}, Y: {y_drift:.3f})')
                    print('[Rune] Arrow keys may have moved character instead of solving rune')

            # Wait for rune animation with adaptive timing
            adaptive_sleep(0.7, min_time=0.5, max_time=1.5)

            for _ in range(3):
                adaptive_sleep(0.2, min_time=0.15, max_time=0.5)
                frame = config.capture.frame
                rune_buff = utils.multi_match(frame[:frame.shape[0] // 8, :],
                                                RUNE_BUFF_TEMPLATE,
                                                threshold=0.9)
                if rune_buff:
                    rune_buff_pos = min(rune_buff, key=lambda p: p[0])
                    _, offset_y = utils.scale_offset(0, _RUNE_BUFF_CURSOR_DY)
                    target = (
                        round(rune_buff_pos[0] + config.capture.window['left']),
                        round(rune_buff_pos[1] + config.capture.window['top'] + offset_y)
                    )
                    interception.move_to(target)
            break

        # Restore original debug setting
        config.debug_adjust = original_debug
        self.rune_active = False

    def request_reload(self):
        """Ask the bot thread to reload routine + command book at the next
        safe point (loop boundary). Safe to call from any thread."""
        if config.routine is None or not config.routine.path:
            print('[Bot] Reload requested but no routine is loaded — ignoring')
            return
        self.reload_requested = True
        print('[Bot] Content reload requested')

    # Max seconds to wait for minimap recalibration during a content reload.
    # Bounded so a reload while the game window is closed cannot block the
    # bot thread forever.
    RELOAD_RECALIBRATE_TIMEOUT = 30

    def request_preset(self, preset_num):
        """Ask the bot thread to load preset N's command book and routine at the
        next loop boundary, e.g. after a character swap. Safe to call from any
        thread; a no-op when that routine is already loaded."""
        paths = config.preset_paths(preset_num)
        if paths is None:
            print(f'[Bot] Preset {preset_num} has no command book/routine — not loading')
            return
        if config.routine is not None and config.routine.path                 and os.path.normcase(os.path.abspath(config.routine.path))                 == os.path.normcase(os.path.abspath(paths[1])):
            if config.capture is not None:
                config.capture.pending_routine = None   # an earlier request for another preset is off
            self.pending_content = None
            return
        self.pending_content = paths
        # From now on the minimap is the new routine's map's: a recalibration before the
        # routine is loaded must not read the old map's cached box (Maple2 2026-12-13).
        if config.capture is not None:
            config.capture.pending_routine = paths[1]
        print(f'[Bot] Preset {preset_num} load requested: {os.path.basename(paths[1])}')

    def _reload_content(self, command_book_path=None, routine_path=None):
        """(Re)load a command book and routine on the bot thread; the current
        ones when no paths are given."""
        print('[Bot] Reloading content...')
        if routine_path:
            config.capture.pending_routine = routine_path
        config.capture.force_recalibrate = True
        config.capture.calibrated = False
        deadline = time.perf_counter() + self.RELOAD_RECALIBRATE_TIMEOUT
        while not config.capture.calibrated and time.perf_counter() < deadline:
            time.sleep(timing.get('position_update'))
        if config.capture.calibrated:
            config.gui.edit.minimap.redraw()
        else:
            print('[Bot] Minimap recalibration timed out — reloading content anyway')

        # Capture the routine path before reloading the command book — a
        # (re)load calls config.routine.clear() unconditionally (a routine
        # CSV is command-book-specific, so switching/reloading the command
        # book invalidates whatever routine was loaded), which would wipe
        # config.routine.path out from under us before we get to reload it.
        routine_path = routine_path or config.routine.path
        command_book_path = command_book_path or self.command_book_path

        try:
            if command_book_path:
                self.load_commands(command_book_path)
            config.routine.load(routine_path)
        finally:
            if config.capture.pending_routine == routine_path:   # not a newer request's
                config.capture.pending_routine = None            # the loaded routine names the map again

        winsound.Beep(523, 200)     # C5
        winsound.Beep(659, 200)     # E5
        winsound.Beep(784, 200)     # G5

    def load_commands(self, file):
        from os.path import basename
        try:
            self.command_book = CommandBook(file)
            self.command_book_path = file
            self.consumables.configure(self.command_book.module)
            config.gui.settings.update_class_bindings()
        except ValueError:
            from tkinter.messagebox import showerror
            showerror(
                title='Command Book Error',
                message=f"Failed to load command book '{basename(file)}'.\n\n"
                        f"Check the console log for details."
            )

