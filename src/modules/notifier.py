"""A module for detecting and notifying the user of dangerous in-game events."""

from src.game.storage import storage
from src.game.scheduler import dailies
from src.game.character_swap import character_swap
from src.modules.twilio import notify_number
from src.modules.listener import Listener
from src.game.world_map import world_map
from src.game.game_guide import game_guide
from src.common import config, utils
from src.common.bot_state import BotState
from src.common.timing import timing
import time
import os
import cv2
from src.common.templates import (
    REVIVE_TEMPLATE, ARDENT_TEMPLATE, EXPOSED_TEMPLATE,
    WORLD_MAP_ICON, MAX_MESO, END_CHAT_TEMPLATE, UNABLE_CC_TEMPLATE,
    thresholds,
    REVIVE_HASH, END_CHAT_HASH, UNABLE_CC_HASH
)
import pygame
import threading
import numpy as np
import keyboard as kb
from src.routine.components import Point
from src.common.vkeys import key_down, key_up, operational_press, press, click, release_all_keys
from src.game import ardent as ardent_win
from src.game import cash_shop as cash_shop_win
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



def get_alert_path(name):
    return os.path.join(Notifier.ALERTS_DIR, f'{name}.mp3')


class Notifier(Configurable):
    DEFAULT_CONFIG = {
        'test': ''
    }
    ALERTS_DIR = os.path.join('assets', 'alerts')

    def __init__(self):
        """Initializes this Notifier object's main thread."""
        super().__init__('notifier')  # Fixed: was using 'controls' which conflicts with Listener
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
        others = 0
        rune_start_time = time.time()
        
        # Frame skip counter for less critical checks (CPU optimization)
        frame_counter = 0
        
        while True:
            if config.state_manager.is_active():
                frame = config.capture.frame
                if frame is None:
                    time.sleep(0.05)
                    continue
                    
                height, width = frame.shape[:2]
                minimap = config.capture.minimap.get('minimap')
                if minimap is None:
                    time.sleep(0.05)
                    continue
                
                # Cache settings once per iteration to avoid repeated GUI access
                auto_settings = config.gui.settings.auto
                
                # Pre-compute grayscale once per iteration (major optimization)
                gray = cv2.cvtColor(frame, cv2.COLOR_BGR2GRAY)
                
                # Increment frame counter for periodic checks
                frame_counter += 1
                
                # Frame differencing: check if minimap changed since last frame.
                # Skips expensive template matching on ~70-90% of static frames.
                minimap_changed = utils.minimap_changed(minimap)

                # Check for revive template (center of screen - use ROI)
                # Use perceptual hash as fast pre-screen (~0.05ms) before
                # expensive template matching (~0.3-0.5ms)
                center_region = (height//4, 3*height//4, width//4, 3*width//4)
                revive_roi_gray = gray[height//4:3*height//4, width//4:3*width//4]
                revive_detected = False
                if REVIVE_HASH is not None and utils.hash_match(revive_roi_gray, REVIVE_HASH):
                    # Hash matched — confirm with precise template matching
                    revive = utils.multi_match_roi(frame, REVIVE_TEMPLATE, center_region, threshold=thresholds.REVIVE, gray=gray)
                    revive_detected = len(revive) > 0
                #Character is dead
                if revive_detected:
                    print("You are dead. Attempting to revive.")
                    config.state_manager.set_state(BotState.REVIVING)
                    
                    # Close any open windows (including ardent window) using the window interface
                    release_all_keys()
                    ardent_win.ensure_closed()
                    
                    # Wait for revive template to completely disappear
                    while len(revive) > 0:
                        release_all_keys()
                        time.sleep(0.1)
                        key_down(config.bot.config['Interact'])
                        time.sleep(1.3)
                        key_up(config.bot.config['Interact'])
                        time.sleep(0.2)
                        revive = utils.multi_match(config.capture.frame, REVIVE_TEMPLATE, threshold=thresholds.REVIVE)
                    
                    print("Revive template cleared. Waiting for map to load...")
                    
                    # Wait for black screen to clear (map to load)
                    # Use the shared wait_black_screen function with timeout
                    if not wait_black_screen(timeout=5):
                        print("[!] Revive black screen wait timed out")
                    
                    print("Map loaded. Resuming bot.")
                    time.sleep(1)
                    config.bot.rune_active = False
                    ardent_win.ensure_closed()  # Close any stray ardent window after revival
                    config.state_manager.set_state(BotState.ENABLED)
                    continue  # Skip remaining checks this iteration

                # Check for unexpected black screen (skip during ardent visits and shortly after revival)
                # Uses is_black_screen helper with stricter threshold for detection
                if config.state_manager.should_check_black_screen():
                    if is_black_screen(frame, threshold=self.room_change_threshold):
                        print("Black screen detected.")
                        if not wait_black_screen(timeout=30):
                            print("[!] Black screen wait timed out, resuming anyway")
                            continue
                        print("Black screen ended.")

                        # Check if we were sent back to town
                        from src.game.town_menu import town_menu
                        in_town = False
                        retries = 3
                        while not in_town and retries > 0:
                            time.sleep(0.6)
                            in_town = town_menu.is_in_town()
                            retries -= 1
                            time.sleep(0.6)

                        if in_town:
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
                            config.state_manager.set_state(BotState.IDLE)
                            time.sleep(2)
                            config.listener.enabled = True
                            world_map.travel_to_bookmark()
                            time.sleep(1.5)
                            config.state_manager.set_state(BotState.ENABLED)
                        else:
                            self._alert('siren')

                #Check whether need to swap to first
                if auto_settings.check_swap_to_first():
                    config.state_manager.set_state(BotState.IDLE)
                    print("Swapping to first character at midnight")
                    time.sleep(0.3)
                    #Travel to henesys
                    release_all_keys()
                    game_guide.travel_henesys()
                    time.sleep(5)
                    #Store pets and meso
                    storage.store_meso()
                    cash_shop_win.store_pets()
                    #Swap to first character
                    character_swap.swap_to_first()
                    cash_shop_win.retrieve_pets()
                    dailies.start_dailies()
                    world_map.travel_to_bookmark()
                    time.sleep(1.5)
                    config.ardent.reset_timer()
                    Listener.toggle_enabled()

                #Check whether stop on max meso
                stop_on_max = auto_settings.stop_on_max.get()
                if stop_on_max and not auto_settings.check_ignore_automation():
                    # Check for max meso
                    # Check bottom right quadrant for max meso popup (ROI optimization)
                    bottom_right = frame[height//2:, width//2:]
                    bottom_right_gray = gray[height//2:, width//2:]
                    max_meso = utils.multi_match(bottom_right, MAX_MESO, threshold=0.7, gray=bottom_right_gray)
                    if(len(max_meso)> 0):
                        config.state_manager.set_state(BotState.IDLE)
                        print("Max meso reached")
                        time.sleep(0.3)
                        release_all_keys()
                        game_guide.travel_henesys()
                        time.sleep(5)
                        swap_char = auto_settings.swap_char.get()
                        if swap_char:
                            cash_shop_win.store_pets()
                            dailies.complete_dailies()
                            dailies.collect_union_coins()
                            storage.store_meso()
                            character_swap.swap_character()
                            cash_shop_win.retrieve_pets()
                            dailies.start_dailies()
                            world_map.travel_to_bookmark()
                            time.sleep(1.5)
                            config.ardent.reset_timer()
                            Listener.toggle_enabled()

                #Check for unable to CC message (only check every 3rd frame - not critical)
                # Use perceptual hash pre-screen to avoid expensive template match
                if frame_counter % 3 == 0:
                    bottom_half_gray = gray[height//2:, :]
                    if UNABLE_CC_HASH is not None and utils.hash_match(bottom_half_gray, UNABLE_CC_HASH, max_distance=12):
                        unable_cc = utils.multi_match_roi(frame, UNABLE_CC_TEMPLATE, 'bottom_half', threshold=thresholds.UNABLE_CC, gray=gray)
                        if len(unable_cc) > 0:
                            press('esc', 1, down_time=0.4)
                
                #Check for end chat template (only check every 5th frame - rare event)
                # Use perceptual hash pre-screen to avoid expensive template match
                if frame_counter % 5 == 0:
                    bottom_half_gray = gray[height//2:, :]
                    if END_CHAT_HASH is not None and utils.hash_match(bottom_half_gray, END_CHAT_HASH, max_distance=12):
                        end_chat = utils.multi_match_roi(frame, END_CHAT_TEMPLATE, 'bottom_half', threshold=thresholds.END_CHAT, gray=gray)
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

                # Check for other players entering the map (every frame - important for safety)
                # Skip if minimap hasn't changed (frame differencing optimization)
                if minimap_changed:
                    filtered = utils.filter_color(minimap, OTHER_RANGES)
                    others = len(utils.multi_match(filtered, OTHER_TEMPLATE, threshold=thresholds.OTHER_PLAYER))
                config.stage_fright = others > 0

                auto_cc = auto_settings.auto_cc.get()

                # if auto cc enabled
                if auto_cc:
                    if others:
                        config.state_manager.set_state(BotState.CHANGING_CHANNELS)
                        print('attempting auto cc')
                        release_all_keys()
                        time.sleep(1)
                        press(config.bot.config["Change Channel"], 1, down_time=0.4)
                        press('right', 1, down_time=0.2)
                        press('enter', 1, down_time=0.4)
                        # Wait for channel change black screen to clear
                        if not wait_black_screen(timeout=15):
                            print('[!] Auto CC black screen timed out')
                            self._alert('siren', message='Auto CC failed')
                            continue
                        print('Auto CC complete, resuming bot')
                        time.sleep(1)
                        config.state_manager.set_state(BotState.ENABLED)
                else:
                    if others != prev_others:
                        if others > prev_others:
                            self._ping('ding')
                        prev_others = others
                

                # Check for rune (every frame - important)
                # Skip if minimap hasn't changed (frame differencing optimization)
                now = time.time()
                if not config.bot.rune_active:
                    if minimap_changed:
                        filtered = utils.filter_color(minimap, RUNE_RANGES)
                        matches = utils.multi_match(filtered, RUNE_TEMPLATE, threshold=thresholds.RUNE)
                    else:
                        matches = []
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

        config.state_manager.set_state(BotState.IDLE)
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

def is_black_screen(frame=None, threshold=0.9):
    """
    Check if the current frame is a black screen.
    Centralized function for consistent black screen detection across the codebase.
    
    :param frame:       Frame to check. If None, uses current capture frame.
    :param threshold:   Ratio of dark pixels (< 15 brightness) to consider as black screen.
                        Default 0.9 (90% dark pixels). Use lower values for stricter detection.
    :return:            True if black screen detected, False otherwise.
    """
    if frame is None:
        frame = config.capture.frame
    if frame is None:
        return False
    
    height, width = frame.shape[:2]
    gray = cv2.cvtColor(frame, cv2.COLOR_BGR2GRAY)
    dark_ratio = np.count_nonzero(gray < 15) / height / width
    return dark_ratio > threshold


def wait_black_screen(timeout=None, confirm_frames=3):
    """
    Waits for the black screen to clear.
    Uses adaptive timing based on system performance.
    Requires multiple consecutive non-black frames for confirmation to avoid false positives.
    
    :param timeout:         Maximum seconds to wait before giving up. Uses adaptive default if None.
    :param confirm_frames:  Number of consecutive non-black frames required to confirm clear.
    :return:                True if map loaded, False if timed out.
    """
    if timeout is None:
        # Adaptive timeout based on system performance
        timeout = timing.get('teleport_wait') * 4
        timeout = max(15, min(60, timeout))
    
    print(f"Waiting for black screen to clear (timeout={timeout}s, confirm_frames={confirm_frames})")
    start_time = time.time()
    poll_interval = timing.get('frame_stabilize')
    clear_count = 0  # Count consecutive non-black frames
    
    while True:
        # Check for timeout
        if time.time() - start_time > timeout:
            print(f"[!] Black screen timeout after {timeout}s")
            return False
            
        frame = config.capture.frame
        if frame is None:
            time.sleep(poll_interval)
            continue
        
        # Use centralized is_black_screen with stricter threshold for "is clear" check
        if not is_black_screen(frame, threshold=0.05):
            clear_count += 1
            if clear_count >= confirm_frames:
                elapsed = time.time() - start_time
                print(f"Black screen cleared after {elapsed:.2f}s")
                return True
        else:
            clear_count = 0  # Reset if we see a black frame again
        
        time.sleep(poll_interval)  # Adaptive polling