"""An interpreter that reads and executes user-created routines."""

import threading
import time
import cv2
import os
import subprocess
import sys
import numpy as np
from src.common import config, utils
from src.routine.routine import Routine
from src.command_book.command_book import CommandBook
from src.routine.components import Point
from src.common.vkeys import press, click
from src.common.interfaces import Configurable
import win32gui
from PIL import ImageGrab
import requests
import json
import asyncio
import ctypes
from ctypes import wintypes
user32 = ctypes.windll.user32
user32.SetProcessDPIAware()


# The rune's buff icon
RUNE_BUFF_TEMPLATE = cv2.imread('assets/rune_buff_template.jpg', 0)

ARDENT_OKAY = cv2.imread('assets/ardent-okay.png', 0)
ARDENT = cv2.imread('assets/ardent.png', 0)


class Bot(Configurable):
    """A class that interprets and executes user-defined routines."""

    DEFAULT_CONFIG = {
        'Interact': 'g',
        'Feed pet': '9',
        'Ardentmill': '=',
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
        self.ardent = 0
        # self.module_name = None
        # self.buff = components.Buff()

        # self.command_book = {}
        # for c in (components.Wait, components.Walk, components.Fall,
        #           components.Move, components.Adjust, components.Buff):
        #     self.command_book[c.__name__.lower()] = c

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
            # print(config.bot_paused)
            if config.enabled and len(config.routine) > 0 and config.bot_paused == False:
                # Buff and feed pets
                auto_settings = config.gui.settings.auto
                auto_ardent = auto_settings.auto_ardent.get()
                if auto_ardent:
                    self._check_ardent()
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
                time.sleep(0.01)

    @utils.run_if_enabled
    def _check_ardent(self):
        try:
            ardent_now = time.time()
            if self.ardent == 0 or ardent_now - self.ardent \
                > 30.5 * 60:
                config.bot_paused = True
                config.black_screen_disabled = True
                time.sleep(0.5)
                print(self.config['Ardentmill'])
                press(self.config['Ardentmill'], 1, down_time=0.3)
                time.sleep(2)
                ardent = utils.multi_match(config.capture.frame, ARDENT, threshold=0.75)
                ardent_btn_pos = min(ardent, key=lambda p: p[0])
                target = (
                    round(ardent_btn_pos[0] + config.capture.window['left']),
                    round(ardent_btn_pos[1] + config.capture.window['top'])
                )
                click(target, button='left')
                time.sleep(0.2)
                click(target, button='left')
                time.sleep(2)
                ardent_okay = utils.multi_match(config.capture.frame, ARDENT_OKAY, threshold=0.75)
                ardent_okay_btn_pos = min(ardent_okay, key=lambda p: p[0])
                target = (
                    round(ardent_okay_btn_pos[0] + config.capture.window['left']),
                    round(ardent_okay_btn_pos[1] + config.capture.window['top'])
                )
                click(target, button='left')
                time.sleep(0.2)
                click(target, button='left')
                time.sleep(5)
                press(self.config['Ardentmill'], 1, down_time=0.4)
                press('up', 2, down_time=0.3)
                time.sleep(6)
                config.black_screen_disabled = False
                config.bot_paused = False
                config.bot.rune_active = False
                self.ardent = time.time()
        except:
            print("Failed to go to ardent")
            config.black_screen_disabled = False
            config.bot_paused = False
            config.bot.rune_active = False
        # remaining_time = ardent_now - self.ardent
        # print("Time since last ardent check" + str(remaining_time))

    @utils.run_if_enabled
    def _solve_rune(self):
        """
        Moves to the position of the rune and solves the arrow-key puzzle.
        :param model:   The TensorFlow model to classify with.
        :param sct:     The mss instance object with which to take screenshots.
        :return:        None
        """

        move = self.command_book['move']
        move(*self.rune_pos).execute()
        time.sleep(0.4)
        adjust = self.command_book['adjust']
        adjust(*self.rune_pos).execute()
        time.sleep(0.2)
        press(self.config['Interact'], 1, down_time=0.2)        # Inherited from Configurable

        print('\nSolving rune:')
        inferences = []
        for _ in range(15):
            # frame = config.capture.frame
            # directions = find_arrow_directions(frame)
            directions = asyncio.run(runesolver3())
            print(directions)
            if(len(directions) == 4):
                print('Solution found, entering result')
                for arrow in directions:
                    press(arrow, 1, down_time=0.1)
                time.sleep(1)
                for _ in range(3):
                    time.sleep(0.3)
                    frame = config.capture.frame
                    rune_buff = utils.multi_match(frame[:frame.shape[0] // 8, :],
                                                    RUNE_BUFF_TEMPLATE,
                                                    threshold=0.9)
                    if rune_buff:
                        rune_buff_pos = min(rune_buff, key=lambda p: p[0])
                        target = (
                            round(rune_buff_pos[0] + config.capture.window['left']),
                            round(rune_buff_pos[1] + config.capture.window['top'])
                        )
                        click(target, button='right')
                self.rune_active = False
                break
                # solution = [directions[0][0], directions[1][0], directions[2][0], directions[3][0]]
            # if solution:
            #     print(len(solution))
            #     print(', '.join(solution))
            #     if solution in inferences:
            #         print('Solution found, entering result')
            #         # for arrow in solution:
            #         #     press(arrow, 1, down_time=0.1)
            #         time.sleep(1)
            #         for _ in range(3):
            #             time.sleep(0.3)
            #             frame = config.capture.frame
            #             rune_buff = utils.multi_match(frame[:frame.shape[0] // 8, :],
            #                                           RUNE_BUFF_TEMPLATE,
            #                                           threshold=0.9)
            #             if rune_buff:
            #                 rune_buff_pos = min(rune_buff, key=lambda p: p[0])
            #                 target = (
            #                     round(rune_buff_pos[0] + config.capture.window['left']),
            #                     round(rune_buff_pos[1] + config.capture.window['top'])
            #                 )
            #                 click(target, button='right')
            #         self.rune_active = False
            #         break
                # elif len(solution) == 4:
                #     inferences.append(solution)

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
        Sets up SSH agent and adds SSH key like autogit.bat before git operations.
        Checks for git changes and only restarts if there are changes.
        """

        utils.print_separator()
        print('[~] Checking for git changes and setting up SSH:')
        
        # Get current directory and set up SSH key path like autogit.bat
        current_dir = os.path.dirname(os.path.abspath(__file__))
        project_root = os.path.dirname(os.path.dirname(current_dir))  # Go up two levels to project root
        key_file = os.path.join(project_root, 'id_ed25519')
        
        # Set up SSH agent and add key first (similar to autogit.bat)
        ssh_env = os.environ.copy()
        try:
            # On Windows, use Git Bash to start SSH agent like autogit.bat
            git_bash_path = r"C:\Program Files\Git\bin\bash.exe"
            
            if os.path.exists(git_bash_path):
                print(f" -  Using Git Bash: {git_bash_path}")
                
                # Create a script similar to autogit.bat but for SSH setup only
                bash_script = f'eval $(ssh-agent); ssh-add "{key_file.replace(os.sep, "/")}"'
                print(f" -  Running bash script: {bash_script}")
                
                result = subprocess.run([git_bash_path, '-c', bash_script], 
                                      capture_output=True, text=True, cwd=project_root)
                
                print(f" -  Git Bash stdout: {result.stdout}")
                if result.stderr:
                    print(f" -  Git Bash stderr: {result.stderr}")
                print(f" -  Git Bash return code: {result.returncode}")
                
                if result.returncode == 0:
                    print(f" -  Successfully set up SSH agent via Git Bash")
                else:
                    print(f" !  Failed to set up SSH agent via Git Bash")
                    
            else:
                print(f" !  Git Bash not found at: {git_bash_path}")
                print(" !  Falling back to direct SSH setup...")
                
                # Fallback: try direct ssh-agent without shell=True
                result = subprocess.run(['ssh-agent'], capture_output=True, text=True)
                print(f" -  Direct SSH agent stdout: {result.stdout}")
                if result.stderr:
                    print(f" -  Direct SSH agent stderr: {result.stderr}")
                print(f" -  Direct SSH agent return code: {result.returncode}")
                
                if result.returncode == 0:
                    # Parse environment variables from output
                    for line in result.stdout.split('\n'):
                        if '=' in line and ('SSH_AUTH_SOCK' in line or 'SSH_AGENT_PID' in line):
                            key, value = line.split('=', 1)
                            value = value.rstrip(';').strip('"\'')
                            ssh_env[key] = value
                            print(f" -  Set environment variable: {key}={value}")
                    
                    # Add SSH key to agent
                    if os.path.exists(key_file):
                        print(f" -  Adding SSH key to agent: {key_file}")
                        add_result = subprocess.run(['ssh-add', key_file], env=ssh_env, capture_output=True, text=True)
                        print(f" -  ssh-add stdout: {add_result.stdout}")
                        if add_result.stderr:
                            print(f" -  ssh-add stderr: {add_result.stderr}")
                        print(f" -  ssh-add return code: {add_result.returncode}")
                        
                        if add_result.returncode == 0:
                            print(f" -  Successfully added SSH key: {key_file}")
                        else:
                            print(f" !  Failed to add SSH key: {key_file}")
                    else:
                        print(f" !  SSH key not found: {key_file}")
                else:
                    print(" !  Failed to start SSH agent")
                    
        except Exception as e:
            print(f" !  Error setting up SSH: {e}")
            import traceback
            print(f" !  Stack trace: {traceback.format_exc()}")

        # Now check for incoming changes from remote only
        try:
            import git
            repo = git.Repo(project_root)
            
            # Check for incoming changes from remote
            has_incoming_changes = False
            try:
                # Get current branch
                current_branch = repo.active_branch.name
                
                # Fetch latest from remote (this doesn't change local files)
                origin = repo.remotes.origin
                fetch_info = origin.fetch()
                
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
                    print(" !  Git authentication or remote access still failed after SSH setup")
                    print(" !  This may indicate:")
                    print(" !    - SSH key is not properly configured for this repository")
                    print(" !    - SSH key passphrase required but not provided")
                    print(" !    - Remote repository URL is incorrect")
                    print(" !    - Network connectivity issues")
                else:
                    print(" !  Failed to check for updates - unable to determine if restart is needed")
                return
            
            print(f" -  Incoming changes: {has_incoming_changes}")
            
            # Only proceed if there are incoming changes or force is True
            if not has_incoming_changes and not force:
                print('\n[~] No incoming changes detected - skipping restart')
                print(' -  Repository is up to date')
                return
            else:
                print('\n[~] Incoming changes detected - proceeding with restart')
                
        except Exception as e:
            error_msg = str(e)
            print(f" !  Error setting up git repository: {e}")
            
            # Check for specific git/SSH errors
            if "exit code(128)" in error_msg or "Could not read from remote repository" in error_msg:
                print(" !  Git authentication or remote access failed even after SSH setup")
                print(" !  This indicates a more fundamental issue with:")
                print(" !    - SSH key configuration")
                print(" !    - Repository access permissions")
                print(" !    - Network connectivity")
                print(" !  Please check your SSH key and repository setup manually")
            else:
                print(" !  Unable to check for updates - git repository may not be initialized")
            print(" !  Skipping update check")
            return
        
        # Restart the program
        print('\n[~] Restarting program...')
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
            
            # Exit the current instance
            os._exit(0)
        except Exception as e:
            print(f" !  Error restarting program: {e}")
            import traceback
            print(f" !  Stack trace: {traceback.format_exc()}")
            print(" !  Please restart the program manually")

async def runesolver3():
    # now=perf_counter()
    print('solving rune2 ..')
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
    sendjson = {
        'image': img.tolist()
    }
    link = 'http://172.16.11.230:8001/'
    link = link + 'predict'
    r = requests.post(url=link, json=sendjson)
    json_data = json.loads(r.text)
    print(json_data['prediction'])
    sms = json_data['prediction']
    # print(f"{sms}")
    directions = []
    for i in range(len(sms)):
        print(sms[i:i+1])
        # PressKey(captchadict[sms[i:i+1]])
        if sms[i:i+1] == 'u':
            print('up')
            directions.append("up")
            # press('up', 1, down_time=0.1)
        if sms[i:i+1] == 'd':
            print('down')
            directions.append("down")
            # press('down', 1, down_time=0.1)
        if sms[i:i+1] == 'l':
            print('left')
            # press('left', 1, down_time=0.1)
            directions.append("left")
        if sms[i:i+1] == 'r':
            print('right')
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
