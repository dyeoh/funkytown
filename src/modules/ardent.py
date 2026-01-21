"""A module for handling Ardentmill visits and related functionality."""

import time
import threading
import cv2
import numpy as np
from src.common import config, utils
from src.common.vkeys import operational_click, operational_press, release_all_keys, press
from src.common.interfaces import Configurable


# Ardent-related templates
ARDENT_OKAY = cv2.imread('assets/ardent-okay.png', 0)
ARDENT = cv2.imread('assets/ardent.png', 0)
MENU_ICON = cv2.imread('assets/menu_icon.png', 0)


class ArdentManager(Configurable):
    """Manages automated trips to Ardentmill."""
    
    DEFAULT_CONFIG = {
        'Ardentmill': 'b',
    }
    
    # Time between ardent trips in seconds (30.5 minutes)
    ARDENT_INTERVAL = 30.5 * 60
    
    def __init__(self):
        """Initialize the ArdentManager with timestamp tracking and threading."""
        super().__init__('keybindings')
        config.ardent = self
        
        self.last_ardent_time = 0
        self.ready = False
        self.thread = threading.Thread(target=self._main)
        self.thread.daemon = True
    
    def start(self):
        """
        Starts this ArdentManager object's thread.
        :return: None
        """
        print('\n[~] Started ardent manager')
        self.thread.start()
    
    def _main(self):
        """
        The main loop that checks and executes ardent visits.
        :return: None
        """
        self.ready = True
        while True:
            if config.bot_state == config.BotState.ENABLED and len(config.routine) > 0:
                # Check if auto ardent is enabled
                auto_settings = config.gui.settings.auto
                auto_ardent = auto_settings.auto_ardent.get()
                
                if auto_ardent and self.should_visit_ardent():
                    self.visit_ardent()
            
            time.sleep(1)  # Check every second
    
    def should_visit_ardent(self):
        """
        Check if it's time to visit Ardentmill.
        
        :return: Boolean indicating if visit is needed
        """
        if self.last_ardent_time == 0:
            return True
        
        elapsed_time = time.time() - self.last_ardent_time
        return elapsed_time > self.ARDENT_INTERVAL
    
    @utils.run_if_enabled
    def visit_ardent(self):
        """
        Execute the full Ardentmill visit sequence.
        Teleports to Ardentmill, waits for map load, and returns.
        
        :return: None
        """
        print("Going to ardent")
        
        # Check if bot state is still valid before proceeding
        if config.bot_state not in (config.BotState.ENABLED, config.BotState.ARDENT):
            print("Ardent visit aborted - bot state changed")
            return
        
        # Open ardent menu
        if not self._open_ardent_menu():
            print("Failed to open ardent menu")
            return
        
        # Click ardent button
        if config.bot_state not in (config.BotState.ENABLED, config.BotState.ARDENT):
            print("Ardent visit aborted - bot state changed")
            release_all_keys()
            press('esc', 1, down_time=0.2)
            return
        if not self._click_ardent_button():
            print("Failed to click ardent button")
            return
        
        # Confirm ardent teleport
        if config.bot_state not in (config.BotState.ENABLED, config.BotState.ARDENT):
            print("Ardent visit aborted - bot state changed")
            release_all_keys()
            press('esc', 1, down_time=0.2)
            return
        if not self._confirm_ardent_teleport():
            print("Failed to confirm ardent teleport")
            return
        
        # Navigate in ardent
        if config.bot_state not in (config.BotState.ENABLED, config.BotState.ARDENT):
            print("Ardent visit aborted - bot state changed")
            release_all_keys()
            return
        self._navigate_ardent()
        
        # Wait for map to load
        if config.bot_state not in (config.BotState.ENABLED, config.BotState.ARDENT):
            print("Ardent visit aborted - bot state changed")
            release_all_keys()
            return
        if not self._wait_for_map_load():
            print("Failed to wait for map load")
            return
        
        # Update timestamp and state
        config.bot.rune_active = False
        self.last_ardent_time = time.time()
        config.set_bot_state(config.BotState.ENABLED)
        print("Successfully completed ardent visit")
    
    def _open_ardent_menu(self):
        """
        Open the Ardentmill menu by pressing the configured key.
        
        :return: Boolean indicating success
        """
        ardent = None
        attempts = 0
        max_attempts = 10
        
        while not ardent and attempts < max_attempts:
            release_all_keys()
            time.sleep(0.1)
            operational_press(self.config['Ardentmill'], 1, down_time=0.3)
            time.sleep(0.7)
            ardent = utils.multi_match(config.capture.frame, ARDENT, threshold=0.75)
            attempts += 1
        
        return ardent is not None
    
    def _click_ardent_button(self):
        """
        Click on the Ardentmill button in the menu.
        
        :return: Boolean indicating success
        """
        config.set_bot_state(config.BotState.ARDENT)
        
        ardent = utils.multi_match(config.capture.frame, ARDENT, threshold=0.75)
        if not ardent:
            return False
        
        ardent_btn_pos = min(ardent, key=lambda p: p[0])
        target = (
            round(ardent_btn_pos[0] + config.capture.window['left']),
            round(ardent_btn_pos[1] + config.capture.window['top'])
        )
        
        operational_click(target, button='left')
        time.sleep(0.5)
        return True
    
    def _confirm_ardent_teleport(self):
        """
        Confirm the Ardentmill teleport by clicking the OK button.
        
        :return: Boolean indicating success
        """
        ardent_okay = None
        attempts = 0
        max_attempts = 5
        
        while not ardent_okay and attempts < max_attempts:
            ardent_okay = utils.multi_match(config.capture.frame, ARDENT_OKAY, threshold=0.75)
            if not ardent_okay:
                time.sleep(0.3)
                attempts += 1
        
        if not ardent_okay:
            return False
        
        ardent_okay_btn_pos = min(ardent_okay, key=lambda p: p[0])
        target = (
            round(ardent_okay_btn_pos[0] + config.capture.window['left']),
            round(ardent_okay_btn_pos[1] + config.capture.window['top'])
        )
        time.sleep(0.2)
        operational_click(target, button='left')
        time.sleep(7)
        return True
    
    def _navigate_ardent(self):
        """
        Perform navigation actions in Ardentmill.
        Presses the ardent key and moves up.
        
        :return: None
        """
        operational_press(self.config['Ardentmill'], 1, down_time=0.4)
        operational_press('up', 2, down_time=0.3)
    
    def _wait_for_map_load(self):
        """
        Wait for the map to fully load after teleporting.
        First waits for black screen to clear, then waits for menu icon.
        
        :return: Boolean indicating success
        """
        # Wait for black screen to clear
        print("Waiting for black screen...")
        if not self._wait_for_black_screen_clear():
            return False
        
        print("Black screen detected")
        time.sleep(1)
        
        # Wait for menu icon to appear
        if not self._wait_for_menu_icon():
            return False
        
        print("Menu icon detected: Map Loaded")
        time.sleep(2)
        return True
    
    def _wait_for_black_screen_clear(self):
        """
        Wait for black screen transition to complete.
        
        :return: Boolean indicating success
        """
        map_loaded = False
        start_time = time.time()
        timeout = 10  # 10 second timeout
        
        while not map_loaded:
            if time.time() - start_time > timeout:
                return False
            
            frame = config.capture.frame
            height, width = frame.shape[:2]
            gray = cv2.cvtColor(frame, cv2.COLOR_BGR2GRAY)
            if np.count_nonzero(gray < 15) / height / width < 0.05:
                map_loaded = True
            else:
                time.sleep(0.1)
        
        return True
    
    def _wait_for_menu_icon(self):
        """
        Wait for the menu icon to appear, indicating map is fully loaded.
        
        :return: Boolean indicating success
        """
        menu_icon = None
        start_time = time.time()
        timeout = 10  # 10 second timeout
        
        while not menu_icon:
            if time.time() - start_time > timeout:
                return False
            
            menu_icon = utils.multi_match(config.capture.frame, MENU_ICON, threshold=0.9)
            if not menu_icon:
                time.sleep(0.5)
        
        return True
    
    def reset_timer(self):
        """
        Reset the ardent timer to current time.
        Useful when character swapping or other events occur.
        
        :return: None
        """
        self.last_ardent_time = time.time()
