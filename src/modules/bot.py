"""An interpreter that reads and executes user-created routines."""

import threading
import time
import cv2
from src.common.templates import REVIVE_TEMPLATE
import os
import subprocess
import sys
import ctypes
import interception
from random import uniform, gauss

from src.modules.notifier import wait_black_screen
from src.modules.rune_solver import solve_rune
from src.common import config, utils
from src.common.timing import timing, adaptive_sleep
from src.routine.routine import Routine
from src.command_book.command_book import CommandBook
from src.routine.components import Point
from src.common.vkeys import operational_click, operational_press, press, click, release_all_keys, release_all_mobbing_keys, restore_all_mobbing_keys
from src.common.interfaces import Configurable
from src.common.events import event_bus
from src.modules.consumables import ConsumableManager


user32 = ctypes.windll.user32
user32.SetProcessDPIAware()


# The rune's buff icon
RUNE_BUFF_TEMPLATE = cv2.imread('assets/detection/buffs/rune_buff.jpg', 0)

MENU_ICON = cv2.imread('assets/ui/game/quickslot/menu_icon.png', 0)
MENU_CHARACTER_HEADER = cv2.imread('assets/ui/menu/character_header.png', 0)




class Bot(Configurable):
    """A class that interprets and executes user-defined routines."""

    DEFAULT_CONFIG = {
        'Interact': 'g',
        'Feed pet': '\\',
        'Change Channel': '`'
    }

    def __init__(self):
        """Loads a user-defined routine on start up and initializes this Bot's main thread."""

        super().__init__('keybindings')
        config.bot = self

        self.rune_active = False
        self.rune_pos = (0, 0)
        self.rune_closest_pos = (0, 0)      # Location of the Point closest to rune
        self.command_book = None            # CommandBook instance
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
        self.thread.start()

    def _main(self):
        """
        The main body of Bot that executes the user's routine.
        :return:    None
        """

        self.ready = True
        config.listener.enabled = True
        last_fed = time.time()
        while True:
            if config.state_manager.can_run_routine() and len(config.routine) > 0:
                # Check if ardent should run before continuing routine
                auto_settings = config.gui.settings.auto
                auto_ardent = auto_settings.auto_ardent.get()
                if auto_ardent and config.ardent and config.ardent.should_visit():
                    print("[Bot] Pausing routine for ardent visit")
                    config.ardent.visit_ardent()
                    print("[Bot] Resuming routine after ardent visit")
                    continue  # Re-check state before running routine
                
                # Consumables and buffs (mobbing keys released for duration)
                release_all_mobbing_keys()
                self.consumables.check_and_apply()
                self.command_book.buff.main()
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
                element = config.routine[config.routine.index]
                event_bus.emit('routine_step', {
                    'index': config.routine.index,
                    'type': type(element).__name__,
                }, severity='debug')
                if self.rune_active and isinstance(element, Point) \
                        and element.location == self.rune_closest_pos:
                    release_all_mobbing_keys()
                    self._solve_rune()
                    restore_all_mobbing_keys()
                element.execute()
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
        
        move = self.command_book['move']
        move(*self.rune_pos).execute()
        
        # Adaptive wait after move
        adaptive_sleep(0.3, min_time=0.2, max_time=0.6)
        
        adjust = self.command_book['adjust']
        
        event_bus.emit('rune_solve_start', {'pos': list(self.rune_pos)})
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
        print(f"Keys currently held: []")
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
                print(f"[Rune] ⚠ Position changed after interact: ({post_interact_pos[0]:.3f}, {post_interact_pos[1]:.3f}) | "
                      f"Drift X: {x_drift:.4f}, Y: {y_drift:.4f}")
                if y_drift > 0.05:  # Fell during interact
                    print(f"[Rune] ⚠ Likely fell during interact, still attempting solve...")
            else:
                print(f"[Rune] ✓ Position stable after interact")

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
                print(f'[Rune] ⚠ Empty result (no arrows detected) - retrying...')
                continue
            
            # Must have exactly 4 directions - anything else is a false positive
            if len(directions) != 4:
                print(f'[Rune] ⚠ Got {len(directions)} directions, need exactly 4 - retrying...')
                continue
            
            # Validate directions are actual arrow keys (prevent garbage input)
            valid_arrows = {'up', 'down', 'left', 'right'}
            if not all(d in valid_arrows for d in directions):
                print(f'[Rune] ⚠ Invalid direction detected - retrying...')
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
                    target = (
                        round(rune_buff_pos[0] + config.capture.window['left']),
                        round(rune_buff_pos[1] + config.capture.window['top'] + 75)
                    )
                    interception.move_to(target)
            break
        
        # Restore original debug setting
        config.debug_adjust = original_debug
        self.rune_active = False
        event_bus.emit('rune_solve_end')

    def load_commands(self, file):
        from os.path import basename
        try:
            self.command_book = CommandBook(file)
            self.consumables.configure(self.command_book.module)
            config.gui.settings.update_class_bindings()
        except ValueError:
            from tkinter.messagebox import showerror
            showerror(
                title='Command Book Error',
                message=f"Failed to load command book '{basename(file)}'.\n\n"
                        f"Check the console log for details."
            )

    def update_program(self, force=False):
        """
        Checks for git changes using GitPython and only restarts if there are incoming changes from remote.
        Returns status string for UI feedback.
        """

        utils.print_separator()
        print('[~] Checking for git changes using GitPython:')
        
        # Get current directory and project root
        current_dir = os.path.dirname(os.path.abspath(__file__))
        project_root = os.path.dirname(os.path.dirname(current_dir))  # Go up two levels to project root
        key_file = os.path.join(project_root, 'id_ed25519')
        
        # Use GitPython for git operations
        try:
            import git
            
            # Set up SSH environment for git operations
            ssh_env = os.environ.copy()
            ssh_env['GIT_SSH_COMMAND'] = f'ssh -i "{key_file}" -o StrictHostKeyChecking=no'
            
            # Initialize repository
            repo = git.Repo(project_root)
            
            # Get current branch
            current_branch = repo.active_branch.name
            print(f" -  Current branch: {current_branch}")
            print(f" -  Using SSH key: {key_file}")
            
            # Check for incoming changes from remote
            has_incoming_changes = False
            try:
                # Set environment for git operations with SSH key
                with repo.git.custom_environment(**ssh_env):
                    # Fetch latest from remote
                    origin = repo.remotes.origin
                    print(f" -  Fetching from remote...")
                    fetch_info = origin.fetch()
                    print(f" -  Fetch completed")
                    
                    # Check if there are commits behind origin
                    commits_behind = list(repo.iter_commits(f'{current_branch}..origin/{current_branch}'))
                    has_incoming_changes = len(commits_behind) > 0
                    
                    print(f" -  Commits behind origin: {len(commits_behind)}")
                    
                    if has_incoming_changes:
                        print(" -  There are incoming changes from remote")
                        
                        # Check if changes are only in control folder
                        control_only_changes = True
                        for commit in commits_behind:
                            for item in commit.stats.files:
                                # Check if the file is NOT in the control folder
                                if not item.startswith('control/') and not item.startswith('control\\'):
                                    control_only_changes = False
                                    print(f" -  Found non-control change: {item}")
                                    break
                            if not control_only_changes:
                                break
                        
                        if control_only_changes:
                            print(" -  All changes are in control folder - skipping restart")
                            has_incoming_changes = False
                        else:
                            print(" -  Changes include files outside control folder - restart needed")
                    else:
                        print(" -  No incoming changes from remote")
                        
            except Exception as e:
                print(f" !  Error checking for incoming changes: {e}")
                # Check if it's a git authentication or remote access issue
                if "exit code(128)" in str(e) or "Could not read from remote repository" in str(e):
                    print(" !  Git authentication or remote access failed")
                    print(" !  This may indicate:")
                    print(" !    - SSH key is not properly configured for this repository")
                    print(" !    - SSH key passphrase required but not provided")
                    print(" !    - Remote repository URL is incorrect")
                    print(" !    - Network connectivity issues")
                    print(" !  Try running 'git fetch' manually to test your git setup")
                else:
                    print(" !  Failed to check for updates - unable to determine if restart is needed")
                return "ERROR"
            
            print(f" -  Incoming changes: {has_incoming_changes}")
            
            # Only proceed if there are incoming changes or force is True
            if not has_incoming_changes and not force:
                print('\n[~] No incoming changes detected - skipping restart')
                print(' -  Repository is up to date')
                return "UP_TO_DATE"
            else:
                print('\n[~] Incoming changes detected - proceeding with update')
                
                # Fetch and apply the latest changes from remote
                try:
                    print(' -  Fetching latest changes from remote...')
                    with repo.git.custom_environment(**ssh_env):
                        # Fetch changes from the remote branch
                        origin = repo.remotes.origin
                        fetch_info = origin.fetch()
                        
                        # Log the fetch results
                        for info in fetch_info:
                            print(f" -  Fetch result: {info.note}")
                        
                        print(' -  Successfully fetched latest changes')
                        
                        # Check if there are local changes
                        if repo.is_dirty():
                            print(' -  Local changes detected, preserving control folder changes...')
                            
                            # Stash local changes
                            repo.git.stash('push', '-m', 'Auto-update: preserving local changes')
                            print(' -  Stashed local changes')
                        
                        # Rebase onto the remote changes (creates clean linear history)
                        print(f' -  Rebasing onto origin/{current_branch}...')
                        try:
                            repo.git.rebase(f'origin/{current_branch}')
                            print(' -  Successfully rebased onto remote changes')
                        except Exception as rebase_error:
                            print(f" !  Rebase failed: {rebase_error}")
                            # Abort the rebase and try to restore stashed changes
                            try:
                                repo.git.rebase('--abort')
                                print(' -  Aborted rebase')
                                if repo.git.stash('list'):
                                    repo.git.stash('pop')
                                    print(' -  Restored stashed changes after rebase failure')
                            except:
                                print(' !  Could not abort rebase or restore stashed changes')
                            raise rebase_error
                        
                        # If we stashed changes, restore them
                        if repo.git.stash('list'):
                            print(' -  Restoring stashed local changes...')
                            try:
                                repo.git.stash('pop')
                                print(' -  Successfully restored local changes')
                            except Exception as stash_error:
                                print(f" !  Warning: Could not restore stashed changes: {stash_error}")
                                print(' -  You may need to manually restore your local control changes')
                        
                        # Verify that we're now up to date
                        commits_behind_after = list(repo.iter_commits(f'{current_branch}..origin/{current_branch}'))
                        if len(commits_behind_after) == 0:
                            print(' -  Repository is now up to date')
                        else:
                            print(f" !  Warning: Still {len(commits_behind_after)} commits behind after rebase")
                        
                except Exception as e:
                    print(f" !  Error fetching/rebasing changes: {e}")
                    print(" !  Update failed - program will not restart")
                    return "ERROR"
                
        except Exception as e:
            error_msg = str(e)
            print(f" !  Error setting up git repository: {e}")
            
            # Check for specific git/SSH errors
            if "exit code(128)" in error_msg or "Could not read from remote repository" in error_msg:
                print(" !  Git authentication or remote access failed")
                print(" !  This indicates a more fundamental issue with:")
                print(" !    - SSH key configuration")
                print(" !    - Repository access permissions")
                print(" !    - Network connectivity")
                print(" !  Please check your SSH key and repository setup manually")
            else:
                print(" !  Unable to check for updates - git repository may not be initialized")
            print(" !  Skipping update check")
            return "ERROR"
        
        # Apply updates and restart the program
        print('\n[~] Applying updates and restarting program...')
        time.sleep(2)  # Give user time to see the message
        
        # Get the path to the main script
        main_script = os.path.join(project_root, 'main.py')
        print(f" -  Main script path: {main_script}")
        print(f" -  Working directory: {project_root}")
        
        # Restart the program
        try:
            # Use subprocess to start a new instance
            print(f" -  Starting new instance with: {sys.executable} {main_script}")
            subprocess.Popen([sys.executable, main_script], cwd=project_root)
            print('[~] New instance started, shutting down current instance...')
            time.sleep(1)
            
            # Shutdown current instance
            os._exit(0)
        except Exception as e:
            print(f" !  Error restarting program: {e}")
            import traceback
            print(f" !  Stack trace: {traceback.format_exc()}")
            print(" !  Please restart the program manually")
