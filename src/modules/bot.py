"""An interpreter that reads and executes user-created routines."""

import threading
import time
import git
import cv2
import os
import numpy as np
import inspect
import importlib
import traceback
from os.path import splitext, basename
from src.common import config, utils
from src.routine import components
from src.routine.routine import Routine
from src.command_book.command_book import CommandBook
from src.routine.components import Point
from src.common.vkeys import press, click
from src.common.interfaces import Configurable
import win32gui
from PIL import ImageGrab
import requests
import json
import pygetwindow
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
        self.submodules = []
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

        # self.update_submodules()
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

    def update_submodules(self, force=False):
        """
        Pulls updates from the submodule repositories. If FORCE is True,
        rebuilds submodules by overwriting all local changes.
        """

        utils.print_separator()
        print('[~] Retrieving latest submodules:')
        self.submodules = []
        repo = git.Repo.init()
        with open('.gitmodules', 'r') as file:
            lines = file.readlines()
            i = 0
            while i < len(lines):
                if lines[i].startswith('[') and i < len(lines) - 2:
                    path = lines[i + 1].split('=')[1].strip()
                    url = lines[i + 2].split('=')[1].strip()
                    self.submodules.append(path)
                    try:
                        repo.git.clone(url, path)       # First time loading submodule
                        print(f" -  Initialized submodule '{path}'")
                    except git.exc.GitCommandError:
                        sub_repo = git.Repo(path)
                        if not force:
                            sub_repo.git.stash()        # Save modified content
                        sub_repo.git.fetch('origin', 'main')
                        sub_repo.git.reset('--hard', 'FETCH_HEAD')
                        if not force:
                            try:                # Restore modified content
                                sub_repo.git.checkout('stash', '--', '.')
                                print(f" -  Updated submodule '{path}', restored local changes")
                            except git.exc.GitCommandError:
                                print(f" -  Updated submodule '{path}'")
                        else:
                            print(f" -  Rebuilt submodule '{path}'")
                        sub_repo.git.stash('clear')
                    i += 3
                else:
                    i += 1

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
