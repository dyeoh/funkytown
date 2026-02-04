"""A module for handling Ardentmill visits and related functionality."""

import time
import cv2
import numpy as np
from typing import Optional, Tuple
from src.common import config, utils
from src.common.bot_state import BotState
from src.common.vkeys import operational_click, operational_press, release_all_keys, press
from src.common.interfaces import Configurable
from src.common.timing import timing, adaptive_sleep, wait_with_timeout
from src.common.ui_interaction import UIInteraction
from src.common.templates import thresholds, load_template


# Ardent-related templates (using centralized loader)
ARDENT_OKAY = load_template('ardent-okay.png')
ARDENT = load_template('ardent.png')
MENU_ICON = load_template('menu_icon.png')


class ArdentManager(Configurable):
    """Manages automated trips to Ardentmill."""
    
    DEFAULT_CONFIG = {
        'Ardentmill': 'b',
    }
    
    # Time between ardent trips in seconds (30.5 minutes)
    ARDENT_INTERVAL = 30.5 * 60
    
    def __init__(self):
        """Initialize the ArdentManager with timestamp tracking."""
        super().__init__('keybindings')
        config.ardent = self
        
        self.last_ardent_time = 0
    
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
        
        # Set state to ARDENT immediately to prevent black screen detection from triggering
        config.state_manager.set_state(BotState.ARDENT)
        
        # Open ardent menu
        if not self._open_ardent_menu():
            print("Failed to open ardent menu")
            return
        
        # Click ardent button
        if not config.state_manager.can_visit_ardent():
            print("Ardent visit aborted - bot state changed")
            release_all_keys()
            press('esc', 1, down_time=0.2)
            return
        if not self._click_ardent_button():
            print("Failed to click ardent button")
            return
        
        # Confirm ardent teleport
        if not config.state_manager.can_visit_ardent():
            print("Ardent visit aborted - bot state changed")
            release_all_keys()
            press('esc', 1, down_time=0.2)
            return
        if not self._confirm_ardent_teleport():
            print("Failed to confirm ardent teleport")
            return
        
        # Navigate in ardent
        if not config.state_manager.can_visit_ardent():
            print("Ardent visit aborted - bot state changed")
            release_all_keys()
            return
        self._navigate_ardent()
        
        # Wait for map to load
        if not config.state_manager.can_visit_ardent():
            print("Ardent visit aborted - bot state changed")
            release_all_keys()
            return
        if not self._wait_for_map_load():
            print("Failed to wait for map load")
            return
        
        # Update timestamp and state
        config.bot.rune_active = False
        self.last_ardent_time = time.time()
        config.state_manager.set_state(BotState.ENABLED)
        print("Successfully completed ardent visit")
    
    def _open_ardent_menu(self):
        """
        Open the Ardentmill menu by pressing the configured key.
        Uses adaptive timing and verification for reliable operation.
        
        :return: Boolean indicating success
        """
        max_attempts = timing.get('menu_open_wait') * 10  # Scale attempts with timing
        attempts = 0
        max_attempts = max(5, min(15, int(max_attempts)))  # Clamp between 5-15
        
        while attempts < max_attempts:
            release_all_keys()
            adaptive_sleep(0.1)
            
            # Press the ardent key with adaptive timing
            key_delay = timing.get('key_down') * 3  # Hold slightly longer for menu activation
            operational_press(self.config['Ardentmill'], 1, down_time=max(0.2, key_delay))
            
            # Wait for menu to appear with adaptive delay
            menu_wait = timing.get('menu_open_wait')
            time.sleep(menu_wait)
            
            # Verify the menu appeared
            ardent = utils.multi_match(config.capture.frame, ARDENT, threshold=thresholds.ARDENT_BUTTON)
            if ardent:
                return True
            
            attempts += 1
            if attempts < max_attempts:
                adaptive_sleep(0.2)  # Brief pause before retry
        
        return False
    
    def _click_ardent_button(self):
        """
        Click on the Ardentmill button in the menu.
        Uses verified click for reliable button interaction.
        
        :return: Boolean indicating success
        """
        # Find the ardent button with retries
        for attempt in range(3):
            ardent = utils.multi_match(config.capture.frame, ARDENT, threshold=thresholds.ARDENT_BUTTON)
            if ardent:
                break
            adaptive_sleep(timing.get('frame_stabilize'))
        
        if not ardent:
            return False
        
        ardent_btn_pos = min(ardent, key=lambda p: p[0])
        target = (
            round(ardent_btn_pos[0] + config.capture.window['left']),
            round(ardent_btn_pos[1] + config.capture.window['top'])
        )
        
        # Click with adaptive timing
        operational_click(target, button='left')
        adaptive_sleep(timing.get('button_click_wait'))
        return True
    
    def _confirm_ardent_teleport(self):
        """
        Confirm the Ardentmill teleport by clicking the OK button.
        Uses template waiting and verified clicking for reliable operation.
        
        :return: Boolean indicating success
        """
        # Wait for OK button to appear with adaptive timing
        max_wait = timing.get('ui_transition') * 3
        attempts = 0
        max_attempts = max(3, int(max_wait * 3))  # Scale attempts with timing
        
        ardent_okay = None
        while not ardent_okay and attempts < max_attempts:
            ardent_okay = utils.multi_match(config.capture.frame, ARDENT_OKAY, threshold=thresholds.ARDENT_OKAY)
            if not ardent_okay:
                adaptive_sleep(timing.get('template_retry_delay'))
                attempts += 1
        
        if not ardent_okay:
            return False
        
        ardent_okay_btn_pos = min(ardent_okay, key=lambda p: p[0])
        target = (
            round(ardent_okay_btn_pos[0] + config.capture.window['left']),
            round(ardent_okay_btn_pos[1] + config.capture.window['top'])
        )
        
        # Small pre-click delay for stability
        adaptive_sleep(0.15)
        operational_click(target, button='left')
        
        # Adaptive teleport wait - this is the map load time
        teleport_wait = timing.get('teleport_wait')
        time.sleep(teleport_wait)
        return True
    
    def _navigate_ardent(self):
        """
        Perform navigation actions in Ardentmill.
        Presses the ardent key and moves up with adaptive timing.
        
        :return: None
        """
        key_delay = timing.get('key_down') * 4
        operational_press(self.config['Ardentmill'], 1, down_time=max(0.3, key_delay))
        operational_press('up', 2, down_time=max(0.2, timing.get('key_down') * 3))
    
    def _wait_for_map_load(self):
        """
        Wait for the map to fully load after teleporting.
        First waits for black screen to clear, then waits for menu icon.
        Uses UIInteraction for more reliable map load detection.
        
        :return: Boolean indicating success
        """
        # Wait for black screen to clear
        print("Waiting for black screen...")
        if not self._wait_for_black_screen_clear():
            return False
        
        print("Black screen detected")
        adaptive_sleep(0.5)  # Small stabilization delay
        
        # Wait for menu icon to appear using UI interaction helper
        if not self._wait_for_menu_icon():
            return False
        
        print("Menu icon detected: Map Loaded")
        
        # Extra stabilization time scaled by timing profile
        stabilize_time = timing.get('frame_stabilize') * 10
        time.sleep(min(3.0, max(1.0, stabilize_time)))
        return True
    
    def _wait_for_black_screen_clear(self):
        """
        Wait for black screen transition to complete.
        Uses adaptive timeout based on system performance profile.
        
        :return: Boolean indicating success
        """
        map_loaded = False
        start_time = time.time()
        # Adaptive timeout - slower systems need more time for map loads
        timeout = timing.get('teleport_wait') * 2
        timeout = max(8, min(20, timeout))  # Clamp between 8-20 seconds
        
        poll_interval = timing.get('frame_stabilize')
        
        while not map_loaded:
            if time.time() - start_time > timeout:
                return False
            
            frame = config.capture.frame
            if frame is None:
                time.sleep(poll_interval)
                continue
                
            height, width = frame.shape[:2]
            gray = cv2.cvtColor(frame, cv2.COLOR_BGR2GRAY)
            if np.count_nonzero(gray < 15) / height / width < 0.05:
                map_loaded = True
            else:
                time.sleep(poll_interval)
        
        return True
    
    def _wait_for_menu_icon(self):
        """
        Wait for the menu icon to appear, indicating map is fully loaded.
        Uses adaptive timing for different system configurations.
        
        :return: Boolean indicating success
        """
        start_time = time.time()
        # Adaptive timeout - VMs may need more time for UI to render
        timeout = timing.get('teleport_wait') * 2
        timeout = max(8, min(20, timeout))
        
        poll_interval = timing.get('frame_stabilize') * 3  # Less aggressive polling
        
        while True:
            if time.time() - start_time > timeout:
                return False
            
            menu_icon = utils.multi_match(config.capture.frame, MENU_ICON, threshold=thresholds.MENU_ICON)
            if menu_icon:
                return True
            
            time.sleep(poll_interval)
    
    def reset_timer(self):
        """
        Reset the ardent timer to current time.
        Useful when character swapping or other events occur.
        
        :return: None
        """
        self.last_ardent_time = time.time()
