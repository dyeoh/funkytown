"""An interpreter that reads and executes user-created routines."""

import threading
import time
import cv2
from src.common.templates import REVIVE_TEMPLATE
import os
import subprocess
import sys
import numpy as np
import interception
import win32gui
import requests
import json
import asyncio
import ctypes
from ctypes import wintypes
from random import uniform, gauss

from src.modules.notifier import wait_black_screen
from src.common import config, utils
from src.common.timing import timing, adaptive_sleep
from src.routine.routine import Routine
from src.command_book.command_book import CommandBook
from src.routine.components import Point
from src.common.vkeys import operational_click, operational_press, press, click, release_all_keys
from src.common.interfaces import Configurable

from PIL import ImageGrab


user32 = ctypes.windll.user32
user32.SetProcessDPIAware()


# The rune's buff icon
RUNE_BUFF_TEMPLATE = cv2.imread('assets/rune_buff_template.jpg', 0)

RUNE_SOLVER_BASE_URL = os.getenv('RUNE_SOLVER_BASE_URL', "http://127.0.0.1:8001")
MENU_ICON = cv2.imread('assets/ui/game/quickslot/menu_icon.png', 0)
MENU_CHARACTER_HEADER = cv2.imread('assets/menu_character_header.png', 0)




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
                
                # Buff and feed pets
                self.command_book.buff.main()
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
                if self.rune_active and isinstance(element, Point) \
                        and element.location == self.rune_closest_pos:
                    self._solve_rune()
                element.execute()
                config.routine.step()
            else:
                # Use adaptive sleep when idle to reduce CPU usage appropriately
                time.sleep(timing.get('position_update'))

    @utils.run_if_enabled
    def _solve_rune(self):
        """
        Moves to the position of the rune and solves the arrow-key puzzle.
        Uses adaptive timing for reliable interaction on all systems.
        
        Safety features:
        - Verifies position after adjust to detect edge falls
        - Re-attempts adjust if position drifted significantly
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
        
        # Tolerances for position verification
        # Rune positions may be recorded slightly off actual platform height
        # Y difference of 0.006 (rune at 0.180, platform at 0.186) is acceptable
        X_TOLERANCE = 0.010  # ~1% screen width
        Y_TOLERANCE = 0.008  # ~0.8% screen height (allow for rune marker offset)
        FALL_THRESHOLD = 0.020  # If Y changes by this during adjust, likely fell
        
        print(f"[Rune] Target position: ({self.rune_pos[0]:.3f}, {self.rune_pos[1]:.3f})")
        
        # Try adjust up to 5 times in case of edge issues
        position_ok = False
        for attempt in range(5):
            pre_adjust_pos = config.player_pos
            print(f"[Rune] Attempt {attempt+1}/5 - Pre-adjust: ({pre_adjust_pos[0]:.3f}, {pre_adjust_pos[1]:.3f})")
            
            adjust(*self.rune_pos).execute()
            time.sleep(0.05)  # Brief settle for position to update after adjust
            post_adjust_pos = config.player_pos
            
            # Calculate errors
            y_drift = abs(post_adjust_pos[1] - pre_adjust_pos[1])
            x_error = abs(post_adjust_pos[0] - self.rune_pos[0])
            y_error = abs(post_adjust_pos[1] - self.rune_pos[1])
            
            print(f"[Rune] Post-adjust: ({post_adjust_pos[0]:.3f}, {post_adjust_pos[1]:.3f}) | "
                  f"X_err: {x_error:.4f}, Y_err: {y_error:.4f}, Y_drift: {y_drift:.4f}")
            
            # Check X position first - if X is good we may already be done
            if x_error <= X_TOLERANCE and y_error <= 0.010:
                # Both X and Y are within tolerance - position is good regardless of drift
                # The bot may have moved vertically (rope) during adjust, which causes drift
                # but if the final position is correct, that's a valid adjustment not a fall
                print(f"[Rune] ✓ Position OK - X correct, Y within rune marker tolerance")
                position_ok = True
                break
            
            # Check for actual fall: Y drifted AND final Y position is far from target
            # This prevents false positives where the bot successfully adjusted Y via rope
            # but the vertical movement was flagged as a "fall"
            if y_drift > FALL_THRESHOLD and y_error > Y_TOLERANCE:
                print(f"[Rune] ⚠ Fall detected (Y_drift: {y_drift:.4f}, Y_err: {y_error:.4f}), moving back to rune...")
                move(*self.rune_pos).execute()
                adaptive_sleep(0.3, min_time=0.2, max_time=0.5)
                continue
            
            # Check X position
            if x_error > X_TOLERANCE:
                print(f"[Rune] ⚠ X still off ({x_error:.4f} > {X_TOLERANCE}), re-adjusting...")
                continue  # Just re-adjust, don't move() which could make it worse
            
            # X is good - check Y
            # If no Y drift (stable platform), accept wider Y tolerance for rune marker offset
            if y_drift < 0.005:  # Stable (no fall during adjust)
                if y_error <= 0.010:
                    print(f"[Rune] ✓ Position OK - X correct, Y stable")
                    position_ok = True
                    break
                else:
                    print(f"[Rune] ⚠ Y off by {y_error:.4f} (stable), trying vertical adjust...")
                    continue
            else:
                # Y drifted but within tolerance - accept if close enough
                if y_error <= Y_TOLERANCE:
                    print(f"[Rune] ✓ Position OK - drift was valid adjustment")
                    position_ok = True
                    break
                print(f"[Rune] ⚠ Y unstable (drift {y_drift:.4f}), trying again...")
                continue
        
        # Ensure all direction keys are released to prevent falls on edge platforms
        release_all_keys()
        
        if position_ok:
            # Position was verified - interact immediately with minimal delay
            # Don't wait long on edge platforms as character can drift
            print(f"[Rune] Position verified, interacting immediately...")
            time.sleep(uniform(0.05, 0.10))  # Brief settle only
        else:
            # Position uncertain - do full stability check
            print(f"[Rune] ⚠ Could not reach rune position after 5 attempts, trying interact anyway...")
            adaptive_sleep(0.3, min_time=0.2, max_time=0.4)
            
            # Position stability check - verify character hasn't drifted during settle
            pre_interact_pos = config.player_pos
            print(f"[Rune] Pre-interact position: ({pre_interact_pos[0]:.3f}, {pre_interact_pos[1]:.3f})")
            
            for stability_check in range(3):
                time.sleep(0.1)  # Brief wait between checks
                current_pos = config.player_pos
                if current_pos and pre_interact_pos:
                    y_drift = abs(current_pos[1] - pre_interact_pos[1])
                    x_drift = abs(current_pos[0] - pre_interact_pos[0])
                    
                    if y_drift > 0.010 or x_drift > 0.010:
                        # Character drifted significantly - try to re-adjust
                        print(f"[Rune] ⚠ Position drifted (X: {x_drift:.4f}, Y: {y_drift:.4f}), re-adjusting...")
                        adjust(*self.rune_pos).execute()
                        release_all_keys()
                        adaptive_sleep(0.2, min_time=0.15, max_time=0.3)
                        pre_interact_pos = config.player_pos
                    else:
                        print(f"[Rune] ✓ Position stable, proceeding to interact")
                        break
        
        # Final position before interact
        final_pos = config.player_pos
        print(f"[Rune] Interacting at: ({final_pos[0]:.3f}, {final_pos[1]:.3f})")
        
        # Use proper interact timing - too short fails to register on edges
        # Human-like variance prevents detection
        interact_down = uniform(0.08, 0.12)
        press(self.config['Interact'], 2, down_time=interact_down)
        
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
            
            directions = asyncio.run(runesolver3())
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

    def load_commands(self, file):
        try:
            self.command_book = CommandBook(file)
            config.gui.settings.update_class_bindings()
        except ValueError:
            pass    # TODO: UI warning popup, say check cmd for errors
        #
        # utils.print_separator()
        # print(f"[~] Loading command book '{basename(file)}':")
        #
        # ext = splitext(file)[1]
        # if ext != '.py':
        #     print(f" !  '{ext}' is not a supported file extension.")
        #     return False
        #
        # new_step = components.step
        # new_cb = {}
        # for c in (components.Wait, components.Walk, components.Fall):
        #     new_cb[c.__name__.lower()] = c
        #
        # # Import the desired command book file
        # module_name = splitext(basename(file))[0]
        # target = '.'.join(['resources', 'command_books', module_name])
        # try:
        #     module = importlib.import_module(target)
        #     module = importlib.reload(module)
        # except ImportError:     # Display errors in the target Command Book
        #     print(' !  Errors during compilation:\n')
        #     for line in traceback.format_exc().split('\n'):
        #         line = line.rstrip()
        #         if line:
        #             print(' ' * 4 + line)
        #     print(f"\n !  Command book '{module_name}' was not loaded")
        #     return
        #
        # # Check if the 'step' function has been implemented
        # step_found = False
        # for name, func in inspect.getmembers(module, inspect.isfunction):
        #     if name.lower() == 'step':
        #         step_found = True
        #         new_step = func
        #
        # # Populate the new command book
        # for name, command in inspect.getmembers(module, inspect.isclass):
        #     new_cb[name.lower()] = command
        #
        # # Check if required commands have been implemented and overridden
        # required_found = True
        # for command in [components.Buff]:
        #     name = command.__name__.lower()
        #     if name not in new_cb:
        #         required_found = False
        #         new_cb[name] = command
        #         print(f" !  Error: Must implement required command '{name}'.")
        #
        # # Look for overridden movement commands
        # movement_found = True
        # for command in (components.Move, components.Adjust):
        #     name = command.__name__.lower()
        #     if name not in new_cb:
        #         movement_found = False
        #         new_cb[name] = command
        #
        # if not step_found and not movement_found:
        #     print(f" !  Error: Must either implement both 'Move' and 'Adjust' commands, "
        #           f"or the function 'step'")
        # if required_found and (step_found or movement_found):
        #     self.module_name = module_name
        #     self.command_book = new_cb
        #     self.buff = new_cb['buff']()
        #     components.step = new_step
        #     config.gui.menu.file.enable_routine_state()
        #     config.gui.view.status.set_cb(basename(file))
        #     config.routine.clear()
        #     print(f" ~  Successfully loaded command book '{module_name}'")
        # else:
        #     print(f" !  Command book '{module_name}' was not loaded")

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

async def runesolver3():
    #add try catch
    # now=perf_counter()
    # hwnd = win32gui.FindWindow(None, "MapleStory")
    handle = user32.FindWindowW(None, 'MapleStory')
    rect = wintypes.RECT()
    user32.GetWindowRect(handle, ctypes.pointer(rect))
    position = win32gui.GetWindowRect(handle)
    x, y, w, h = position
    # runepos = (x+121, y+143, x+697, y+371) # 800x600
    # runepos = (x+221, y+143, x+797, y+371) # 1074x768
    # runepos = (x+341, y+143, x+917, y+371) # 1280x720
    runepos = (x+381, y+143, x+957, y+371) # 1366x768
    # runepos = (x+631, y+143, x+1207, y+371) # 1920x1080 # if this coordinate not work, lemme know!
    print(x,y,w,h)
    screenshot = ImageGrab.grab(runepos,all_screens=True)
    # screenshot.show()
    # time.sleep(5)
    img = np.array(screenshot)

    # Prepare JSON payload
    try:
        sendjson = {
            'image': img.tolist()
        }
    except Exception as e:
        print(f"Failed to prepare JSON payload: {e}")
        return []
    
    r = None
    # Send request to rune solver API
    try:
        link = RUNE_SOLVER_BASE_URL + '/predict'
        r = requests.post(url=link, json=sendjson, timeout=10)
        r.raise_for_status()  # Raise exception for HTTP errors
    except requests.exceptions.Timeout:
        print("Request to rune solver timed out")
        return []
    except requests.exceptions.ConnectionError:
        print("Failed to connect to rune solver API")
        return []
    except requests.exceptions.HTTPError as e:
        print(f"HTTP error from rune solver API: {e}")
        return []
    except Exception as e:
        print(f"Request to rune solver failed: {e}")
        return []
    
    # Parse JSON response
    try:
        json_data = json.loads(r.text)
        if 'prediction' not in json_data:
            print("Invalid response format from rune solver")
            return []
        
        print(json_data['prediction'])
        sms = json_data['prediction']
        
        if not sms or len(sms) == 0:
            print("Empty prediction received")
            return []
            
    except json.JSONDecodeError as e:
        print(f"Failed to parse JSON response: {e}")
        return []
    except Exception as e:
        print(f"Failed to process API response: {e}")
        return []
    finally:
        # Clean up response object
        if r is not None:
            r.close()
            del r
    
    directions = []
    for i in range(len(sms)):
        # print(sms[i:i+1])
        # PressKey(captchadict[sms[i:i+1]])
        if sms[i:i+1] == 'u':
            # print('up')
            directions.append("up")
            # press('up', 1, down_time=0.1)
        if sms[i:i+1] == 'd':
            # print('down')
            directions.append("down")
            # press('down', 1, down_time=0.1)
        if sms[i:i+1] == 'l':
            # print('left')
            # press('left', 1, down_time=0.1)
            directions.append("left")
        if sms[i:i+1] == 'r':
            # print('right')
            # press('right', 1, down_time=0.1)
            directions.append("right")
        time.sleep(0.001)
    return directions


def find_arrow_directions(img, debug=False):
    """
    Given an image in BGRA format, will attempt to find "arrows" through
    classifying the directions of gradients that start and end at certain HSV values.
    Debugging will show parsed pictures of the image.
    """
    bgr = cv2.cvtColor(img, cv2.COLOR_BGRA2BGR)
    hsv = cv2.cvtColor(bgr, cv2.COLOR_BGR2HSV)
    h, s, v = cv2.split(hsv)
    m, n = len(h), len(h[0])
    valid_gradient = []
    directions = []

    if debug:
        visited = [[False for _ in range(n)] for _ in range(m)]
        canvas = np.zeros(img.shape[:2], dtype="uint8")

    def hue_is_red(r, c):
        """
        Returns a boolean value based on whether a certain pixel is a "red" color.
        """
        return 5 <= h[r][c] <= 12 and s[r][c] >= 65 and v[r][c] >= 128

    def hue_is_valid(r1, c1, r2, c2, diff):
        """
        Returns a boolean value based on whether two pixels are within a certain HSV range of each other.
        """
        return abs(int(h[r1][c1]) - int(h[r2][c2])) <= diff and s[r2][c2] >= 150 and v[r2][c2] >= 150 and h[r2][c2] <= 70

    def near_gradient(r, c):
        """
        Returns a boolean value based on whether or not a certain pixel is around an already discovered gradient.
        """
        for i, j in valid_gradient:
            if abs(i-r) < 15 and abs(c-j) < 15:
                return True
        return False

    def gradient_exists(r1, c1, delta_r, delta_c):
        """
        Given a starting pixel and unit value representing a direction, check if a gradient exists.
        """
        if near_gradient(r1, c1):
            return False

        tmp_r1, tmp_c1 = r1, c1
        rune_gradient = False
        # The directional arrows that appear in runes are around 30 pixels long.
        for _ in range(30):
            r2 = tmp_r1 + delta_r
            c2 = tmp_c1 + delta_c
            if 0 <= r2 < m and 0 <= c2 < n:
                # Check if the next pixel maintains the gradient.
                if hue_is_valid(tmp_r1, tmp_c1, r2, c2, 10):
                    # If the pixel is a green-ish color, it is a possible arrow.
                    if 50 <= h[r2][c2] <= 70:
                        rune_gradient = True
                        valid_gradient.append((r1, c1))
                        break
                    tmp_r1 = r2
                    tmp_c1 = c2
                else:
                    break
            else:
                break

        return rune_gradient

    def expand_gradient(r1, c1, direction):
        """
        Given a starting pixel and gradient direction, we can DFS to expand the gradient.
        Arrow(s) had horizontal hue changes of 10 and vertical hue changes of 2.
        """
        stack = [(r1, c1)]
        while stack:
            r2, c2 = stack.pop()
            visited[r2][c2] = True
            if r2 + 1 < m:
                if not visited[r2 + 1][c2] and hue_is_valid(r2, c2, r2 + 1, c2, 2 if direction else 10):
                    stack.append((r2 + 1, c2))
            if r2 - 1 >= 0:
                if not visited[r2 - 1][c2] and hue_is_valid(r2, c2, r2 - 1, c2, 2 if direction else 10):
                    stack.append((r2 - 1, c2))
            if c2 + 1 < n:
                if not visited[r2][c2 + 1] and hue_is_valid(r2, c2, r2, c2 + 1, 10 if direction else 2):
                    stack.append((r2, c2 + 1))
            if c2 - 1 >= 0:
                if not visited[r2][c2 - 1] and hue_is_valid(r2, c2, r2, c2 - 1, 10 if direction else 2):
                    stack.append((r2, c2 - 1))
            canvas[r2][c2] = 180

    def find_direction(r, c):
        """
        Given a starting pixel, returns the direction of any gradients found to exist.
        """
        if gradient_exists(r, c, 0, -1):
            return "right"
        elif gradient_exists(r, c, 0, 1):
            return "left"
        elif gradient_exists(r, c, -1, 0):
            return "down"
        elif gradient_exists(r, c, 1, 0):
            return "up"
        else:
            return None

    # The rune captcha was observed to appear within this part of the application window on 800x600 resolution.
    for r in range(150, 575):
        for c in range(150, 950):
            # Arrows start at a red-ish color and are around 15 pixels apart.
            if hue_is_red(r, c) and not near_gradient(r, c):
                direction = find_direction(r, c)
                if direction:
                    directions.append((direction, (r, c)))
                    if debug:
                        if direction == "left" or direction == "right":
                            expand_gradient(r, c, 1)
                        else:
                            expand_gradient(r, c, 0)

    if debug:
        cv2.imshow("Hue", h)
        cv2.imshow("Saturation", s)
        cv2.imshow("Value", v)
        cv2.imshow("Original", img)
        cv2.imshow("Parsed", canvas)
        cv2.waitKey(0)

    return sorted(directions, key=lambda x: x[1][1])


if __name__ == "__main__":
    for file_name in os.listdir("docs/rune_screenshots"):
        if file_name.endswith(".png"):
            img = cv2.imread("docs/rune_screenshots/" + file_name)
            print(f'File:{file_name}, Directions={find_arrow_directions(img, True)}')
