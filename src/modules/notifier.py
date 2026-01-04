"""A module for detecting and notifying the user of dangerous in-game events."""

from src.modules.storage import store_meso
from src.modules.dailies import collect_union_coins, complete_dailies, start_dailies
from src.modules.character_swap import swap_character, swap_to_first
from src.modules.twilio import notify_number
from src.modules.listener import Listener
from src.modules.travel import travel_henesys, travel_to_bookmark
from src.common import config, utils
import time
import os
import cv2
import pygame
import threading
import numpy as np
import keyboard as kb
from src.routine.components import Point
from src.common.vkeys import operational_click, operational_press, press, click, release_all_keys
from src.common.interfaces import Configurable

# A rune's symbol on the minimap
RUNE_RANGES = (
    ((141, 148, 245), (146, 158, 255)),
)
rune_filtered = utils.filter_color(cv2.imread('assets/rune_template.png'), RUNE_RANGES)
RUNE_TEMPLATE = cv2.cvtColor(rune_filtered, cv2.COLOR_BGR2GRAY)

# Other players' symbols on the minimap
OTHER_RANGES = (
    ((0, 245, 215), (10, 255, 255)),
)
other_filtered = utils.filter_color(cv2.imread('assets/other_template.png'), OTHER_RANGES)
OTHER_TEMPLATE = cv2.cvtColor(other_filtered, cv2.COLOR_BGR2GRAY)

# The Elite Boss's warning sign
# ELITE_TEMPLATE = cv2.imread('assets/graveyard_template.png', 0)
REVIVE_TEMPLATE = cv2.imread('assets/revive_template.png', 0)
UNABLE_MUSH_TEMPLATE = cv2.imread('assets/unablemush.png', 0)
UNABLE_CC_TEMPLATE = cv2.imread('assets/unable_cc.png', 0)
END_CHAT_TEMPLATE = cv2.imread('assets/end_chat.png', 0)
MAX_MESO = cv2.imread('assets/max_meso.png', 0)
EXPOSED_TEMPLATE = cv2.imread('assets/exposed.png', 0)
WORLD_MAP_ICON = cv2.imread('assets/world_map_icon.png', 0)
TOWN_MENU_EXPAND = cv2.imread('assets/town_menu_expand.png', 0)

def get_alert_path(name):
    return os.path.join(Notifier.ALERTS_DIR, f'{name}.mp3')


class Notifier(Configurable):
    DEFAULT_CONFIG = {
        'test': ''
    }
    ALERTS_DIR = os.path.join('assets', 'alerts')

    def __init__(self):
        """Initializes this Notifier object's main thread."""
        super().__init__('controls')
        config.notifier = self
        pygame.mixer.init()
        self.mixer = pygame.mixer.music

        self.ready = False
        self.thread = threading.Thread(target=self._main)
        self.thread.daemon = True

        self.room_change_threshold = 0.9
        self.rune_alert_delay = 360         # 4.5 minutes

    def start(self):
        """Starts this Notifier's thread."""

        print('\n[~] Started notifier')
        self.thread.start()

    def _main(self):
        self.ready = True
        prev_others = 0
        rune_start_time = time.time()
        while True:
            if config.bot_state == config.BotState.ENABLED:
                frame = config.capture.frame
                height, width, _ = frame.shape
                minimap = config.capture.minimap['minimap']

                # Check for unexpected black screen
                gray = cv2.cvtColor(frame, cv2.COLOR_BGR2GRAY)
                if np.count_nonzero(gray < 15) / height / width > self.room_change_threshold:
                    config.set_bot_state(config.BotState.BLACK_SCREEN)
                    print("Black screen detected.")
                    wait_black_screen()
                    print("Black screen ended.")

                    #Town menu expansion
                    town_menu_expand = None
                    retries = 3
                    while not town_menu_expand and retries > 0:
                        time.sleep(0.6)
                        town_menu_expand = utils.multi_match(config.capture.frame,
                                                TOWN_MENU_EXPAND,
                                                threshold=0.8)
                        retries -= 1
                        time.sleep(0.6)
                    
                    if town_menu_expand:
                        print("[!] Sent back to town! Waiting for exposed message")
                        time.sleep(10)
                        exposed = utils.multi_match(config.capture.frame, EXPOSED_TEMPLATE, threshold=0.8)
                        if len(exposed) > 0:
                            print("You have been exposed!")
                            operational_press('enter', 1, down_time=0.5)
                            print("Closing exposed dialog...")
                            time.sleep(2)

                    world_map_icon = utils.multi_match(config.capture.frame, WORLD_MAP_ICON, threshold=0.8)
                    if len(world_map_icon) > 0:
                        print("World map detected, attempting to travel back to bookmark...")
                        self.mixer.stop()
                        time.sleep(2)
                        config.listener.enabled = True
                        travel_to_bookmark()
                        time.sleep(1.5)
                        Listener.toggle_enabled()
                    else:
                        self._alert('siren')


                    # if not config.black_screen_disabled:
                    #     config.enabled = False
                    #     # self._alert('siren')
                    #     wait_black_screen()
                    #     print("Black screen ended.")
                    #     time.sleep(5)
                    #     exposed = utils.multi_match(config.capture.frame, EXPOSED_TEMPLATE, threshold=0.8)
                    #     if len(exposed) > 0:
                    #         print("You have been exposed!")
                    #         operational_press('enter', 1, down_time=0.5)
                    #         print("Closing exposed dialog...")
                    #         time.sleep(2)
                    #     world_map_icon = utils.multi_match(config.capture.frame, WORLD_MAP_ICON, threshold=0.8)
                    #     if len(world_map_icon) > 0:
                    #         print("World map detected, attempting to travel back to bookmark...")
                    #         self.mixer.stop()
                    #         time.sleep(2)
                    #         config.listener.enabled = True
                    #         travel_to_bookmark()
                    #         time.sleep(1.5)
                    #         Listener.toggle_enabled()
                    #     else:
                    #         self._alert('siren')
                        

                    # elif config.changing_channel:
                    #     time.sleep(5)
                    #     config.black_screen_disabled = False
                    #     config.bot_paused = False
                    #     config.changing_channel = False

                # Check for elite warning
                # elite_frame = frame[height // 4:3 * height // 4, width // 4:3 * width // 4]
                # elite = utils.multi_match(config.capture.frame, UNABLE_MUSH_TEMPLATE, threshold=0.75)
                # if(len(elite)> 0):
                #     self._alert('siren', message="Unable to connect to server")

                #Check whether need to swap to first
                auto_settings = config.gui.settings.auto

                if auto_settings.check_swap_to_first():
                    config.set_bot_state(config.BotState.IDLE)
                    print("Swapping to first character at midnight")
                    time.sleep(0.3)
                    #Travel to henesys
                    release_all_keys()
                    travel_henesys()
                    time.sleep(5)
                    #Store pets and meso
                    store_meso()
                    Listener.store_pets()
                    #Swap to first character
                    swap_to_first()
                    Listener.retrieve_pets()
                    start_dailies()
                    travel_to_bookmark()
                    time.sleep(1.5)
                    self.ardent = time.time()
                    Listener.toggle_enabled()

                #Check whether stop on max meso
                stop_on_max = auto_settings.stop_on_max.get()
                if stop_on_max and not auto_settings.check_ignore_automation():
                    # Check for max meso
                    # Check bottom right quadrant for max meso popup
                    bottom_right = config.capture.frame[height//2:, width//2:]
                    max_meso = utils.multi_match(bottom_right, MAX_MESO, threshold=0.7)
                    if(len(max_meso)> 0):
                        config.set_bot_state(config.BotState.IDLE)
                        print("Max meso reached")
                        auto_settings = config.gui.settings.auto
                        time.sleep(0.3)
                        release_all_keys()
                        travel_henesys()
                        time.sleep(5)
                        swap_char = auto_settings.swap_char.get()
                        if swap_char:
                            Listener.store_pets()
                            complete_dailies()
                            collect_union_coins()
                            store_meso()
                            swap_character()
                            Listener.retrieve_pets()
                            start_dailies()
                            travel_to_bookmark()
                            time.sleep(1.5)
                            self.ardent = time.time()
                            Listener.toggle_enabled()

                #Check for unable to CC message
                unable_cc = utils.multi_match(config.capture.frame, UNABLE_CC_TEMPLATE, threshold=0.5)
                if(len(unable_cc)> 0):
                    press('esc', 1, down_time=0.4)
                
                #Check for revive template
                revive = utils.multi_match(config.capture.frame, REVIVE_TEMPLATE, threshold=0.75)
                if len(revive) > 0:
                    print("You are dead. Attempting to revive.")
                    config.set_bot_state(config.BotState.IDLE)
                    revive = utils.multi_match(config.capture.frame, REVIVE_TEMPLATE, threshold=0.75)
                    revive_btn_pos = min(revive, key=lambda p: p[0])
                    target = (
                        round(revive_btn_pos[0] + config.capture.window['left']),
                        round(revive_btn_pos[1] + config.capture.window['top'])
                    )
                    operational_click(target, button='left')
                    time.sleep(0.2)
                    operational_click(target, button='left')
                    time.sleep(0.2)
                    operational_click((target[0] + 350, target[1]), button='left')
                    wait_black_screen()
                    print("You have been revived.")
                    time.sleep(1)
                    config.bot.rune_active = False
                    if config.bot_state != config.BotState.ARDENT:
                        config.set_bot_state(config.BotState.ENABLED)
                
                #Check for end chat template
                end_chat = utils.multi_match(config.capture.frame, END_CHAT_TEMPLATE, threshold=0.75)
                if len(end_chat) > 0:
                    end_chat_pos = min(end_chat, key=lambda p: p[0])
                    target = (
                        round(end_chat_pos[0] + config.capture.window['left']),
                        round(end_chat_pos[1] + config.capture.window['top'])
                    )
                    click(target, button='left')
                    time.sleep(0.2)
                    click(target, button='left')
                    time.sleep(0.2)
                    click((target[0] + 350, target[1]), button='left')
                    time.sleep(5)

                # Check for other players entering the map
                filtered = utils.filter_color(minimap, OTHER_RANGES)
                others = len(utils.multi_match(filtered, OTHER_TEMPLATE, threshold=0.5))
                config.stage_fright = others > 0

                auto_settings = config.gui.settings.auto
                auto_cc = auto_settings.auto_cc.get()

                # if auto cc enabled
                if auto_cc:
                    if others:
                        config.set_bot_state(config.BotState.IDLE)
                        print('attempting auto cc')
                        time.sleep(1)
                        press(config.bot.config["Change Channel"], 1, down_time = 0.4)
                        press('right', 1, down_time=0.2)
                        press('enter', 1, down_time= 0.4)
                        # config.bot_paused = False
                else:
                    if others != prev_others:
                        if others > prev_others:
                            self._ping('ding')
                        prev_others = others
                

                # Check for rune
                now = time.time()
                if not config.bot.rune_active:
                    filtered = utils.filter_color(minimap, RUNE_RANGES)
                    matches = utils.multi_match(filtered, RUNE_TEMPLATE, threshold=0.9)
                    rune_start_time = now
                    if matches and config.routine.sequence:
                        abs_rune_pos = (matches[0][0], matches[0][1])
                        config.bot.rune_pos = utils.convert_to_relative(abs_rune_pos, minimap)
                        distances = list(map(distance_to_rune, config.routine.sequence))
                        index = np.argmin(distances)
                        config.bot.rune_closest_pos = config.routine[index].location
                        config.bot.rune_active = True
                        self._ping('rune_appeared', volume=0.75)
                elif now - rune_start_time > self.rune_alert_delay:     # Alert if rune hasn't been solved
                    config.bot.rune_active = False
                    self._alert('siren', message="Couldn't solve a rune")
            time.sleep(0.05)

    def _alert(self, name, volume=0.75, message="I'm stuck"):
        """
        Plays an alert to notify user of a dangerous event. Stops the alert
        once the key bound to 'Start/stop' is pressed.
        """

        config.set_bot_state(config.BotState.IDLE)
        config.listener.enabled = False
        self.mixer.load(get_alert_path(name))
        self.mixer.set_volume(volume)
        self.mixer.play(-1)
        notify_number(message)
        while not kb.is_pressed(config.listener.config['Start/stop']):
            time.sleep(0.1)
        self.mixer.stop()
        time.sleep(2)
        config.listener.enabled = True

    def _ping(self, name, volume=0.5):
        """A quick notification for non-dangerous events."""

        self.mixer.load(get_alert_path(name))
        self.mixer.set_volume(volume)
        self.mixer.play()


#################################
#       Helper Functions        #
#################################
def distance_to_rune(point):
    """
    Calculates the distance from POINT to the rune.
    :param point:   The position to check.
    :return:        The distance from POINT to the rune, infinity if it is not a Point object.
    """

    if isinstance(point, Point):
        return utils.distance(config.bot.rune_pos, point.location)
    return float('inf')

def wait_black_screen():
    map_loaded = False
    
    while not map_loaded:
        frame = config.capture.frame
        height, width = frame.shape[:2]
        gray = cv2.cvtColor(frame, cv2.COLOR_BGR2GRAY)
        if np.count_nonzero(gray < 15) / height / width < 0.05:
            map_loaded = True