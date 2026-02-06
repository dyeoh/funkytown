"""
Ardent Window Implementation
=============================

Window interface for the Ardentmill travel menu.
Handles detection, opening, closing, and travel to/from Ardentmill.

The Ardent window can only be opened while in-game (town or hunting).
It provides quick travel to Ardentmill for crafting/profession activities.
"""

import time
from typing import List, Optional

from src.common import config, utils
from src.common.timing import timing, adaptive_sleep
from src.common.templates import load_template, thresholds
from src.common.vkeys import operational_click, operational_press, release_all_keys, press
from src.common.bot_state import BotState
from src.common.interfaces import Configurable
from src.gui.windows import (
    WindowInterface, 
    WindowState, 
    GameContext, 
    DetectionResult,
    CursorSafety
)


# Templates for Ardent window detection
ARDENT_BUTTON = load_template('ui/game/window/ardent/ardent.png')
ARDENT_OKAY = load_template('ui/game/window/ardent/ardent-okay.png')
MENU_ICON = load_template('ui/game/quickslot/menu_icon.png')


class ArdentWindow(WindowInterface, Configurable):
    """
    Interface for the Ardentmill travel window.
    
    States:
        CLOSED: No ardent menu visible
        OPEN: Ardent button menu is visible
        CONFIRMING: OK button dialog is visible
        
    Usage:
        ardent = ArdentWindow()
        
        # Check if window is open
        if ardent.is_open():
            print("Ardent menu is showing")
        
        # Open the window
        if ardent.open():
            # Click the travel button
            ardent.travel_to_ardent()
        
        # Full travel sequence
        ardent.visit_ardent()  # Opens, travels, waits, returns
    """
    
    DEFAULT_CONFIG = {
        'Ardentmill': 'b',  # Key to toggle ardent menu
    }
    
    # Time between ardent trips in seconds (30.5 minutes)
    ARDENT_INTERVAL = 30.5 * 60
    
    def __init__(self):
        """Initialize the ArdentWindow with both interfaces."""
        WindowInterface.__init__(self, name="Ardent")
        Configurable.__init__(self, 'keybindings')
        
        # Register with global config
        config.ardent = self
        
        self.last_visit_time = 0
        self._confirm_dialog_open = False
    
    @property
    def ardent_key(self) -> str:
        """Get the configured ardent menu key."""
        return self.config.get('Ardentmill', 'b')
    
    def get_valid_contexts(self) -> List[GameContext]:
        """Ardent window can be opened in-game only."""
        return [GameContext.IN_GAME_TOWN, GameContext.IN_GAME_HUNTING]
    
    def _detect_open(self) -> DetectionResult:
        """
        Detect if the Ardent menu is open.
        
        Checks for either the main ardent button or the OK confirmation dialog.
        Moves cursor to safe position first to avoid covering UI.
        """
        # Check for main ardent button
        result = self.detect_template(
            ARDENT_BUTTON, 
            threshold=thresholds.ARDENT_BUTTON,
            move_cursor_safe=True
        )
        
        if result.found:
            self._confirm_dialog_open = False
            return result
        
        # Check for OK confirmation dialog
        result = self.detect_template(
            ARDENT_OKAY,
            threshold=thresholds.ARDENT_OKAY,
            move_cursor_safe=False  # Already moved
        )
        
        if result.found:
            self._confirm_dialog_open = True
            return result
        
        self._confirm_dialog_open = False
        return DetectionResult(found=False)
    
    def _do_open(self) -> bool:
        """Press the ardent key to open the menu."""
        release_all_keys()
        adaptive_sleep(0.1)
        
        key_delay = timing.get('key_down') * 3
        operational_press(self.ardent_key, 1, down_time=max(0.2, key_delay))
        
        # Wait for menu to appear
        adaptive_sleep(timing.get('menu_open_wait'))
        return True
    
    def _do_close(self) -> bool:
        """Press ESC to close the menu."""
        release_all_keys()
        adaptive_sleep(0.1)
        
        press('esc', 1, down_time=0.2)
        adaptive_sleep(timing.get('menu_close_wait'))
        return True
    
    def is_confirmation_open(self) -> bool:
        """
        Check if the OK confirmation dialog is visible.
        
        Returns:
            True if the OK button is visible
        """
        # Force fresh detection
        self.is_open(use_cache=False)
        return self._confirm_dialog_open
    
    def click_ardent_button(self) -> bool:
        """
        Click the Ardentmill travel button in the menu.
        
        Assumes the menu is already open.
        
        Returns:
            True if button was found and clicked
        """
        if not self.is_open():
            print(f"[{self.name}] Cannot click button - menu not open")
            return False
        
        return self.click_template(ARDENT_BUTTON, threshold=thresholds.ARDENT_BUTTON)
    
    def click_ok_button(self) -> bool:
        """
        Click the OK confirmation button.
        
        Returns:
            True if button was found and clicked
        """
        CursorSafety.move_cursor_safe()
        adaptive_sleep(timing.get('frame_stabilize'))
        
        result = self.detect_template(ARDENT_OKAY, threshold=thresholds.ARDENT_OKAY, move_cursor_safe=False)
        
        if not result.found or result.position is None:
            return False
        
        window = config.capture.window
        target = (
            round(result.position[0] + window['left']),
            round(result.position[1] + window['top'])
        )
        
        adaptive_sleep(0.15)  # Pre-click stability
        operational_click(target, button='left')
        
        # Wait for teleport to initiate
        adaptive_sleep(timing.get('teleport_wait'))
        return True
    
    def wait_for_map_load(self, timeout: float = None) -> bool:
        """
        Wait for map to load after teleporting.
        
        Waits for black screen to clear, then for menu icon to appear.
        
        Args:
            timeout: Maximum time to wait (uses adaptive default if None)
        
        Returns:
            True if map loaded successfully
        """
        if timeout is None:
            timeout = timing.get('teleport_wait') * 2
            timeout = max(8, min(20, timeout))
        
        print(f"[{self.name}] Waiting for black screen to clear...")
        # Lazy import to avoid circular dependency
        from src.modules.notifier import wait_black_screen
        if not wait_black_screen(timeout=timeout):
            print(f"[{self.name}] Black screen clear timeout")
            return False
        
        print(f"[{self.name}] Black screen cleared")
        adaptive_sleep(0.5)
        
        # Wait for menu icon (indicates map fully loaded)
        if not self._wait_for_menu_icon(timeout=timeout):
            print(f"[{self.name}] Menu icon timeout")
            return False
        
        print(f"[{self.name}] Map loaded successfully")
        
        # Extra stabilization
        stabilize_time = timing.get('frame_stabilize') * 10
        time.sleep(min(3.0, max(1.0, stabilize_time)))
        return True
    
    def _wait_for_menu_icon(self, timeout: float = 10) -> bool:
        """Wait for menu icon to appear, indicating map is loaded."""
        start = time.time()
        poll_interval = timing.get('frame_stabilize') * 3
        
        while time.time() - start < timeout:
            CursorSafety.move_cursor_safe()
            adaptive_sleep(timing.get('frame_stabilize'))
            
            matches = utils.multi_match(
                config.capture.frame, 
                MENU_ICON, 
                threshold=thresholds.MENU_ICON
            )
            if matches:
                return True
            
            time.sleep(poll_interval)
        
        return False
    
    def should_visit(self) -> bool:
        """
        Check if it's time to visit Ardentmill.
        
        Also checks that bot is in a valid state (not reviving, changing channels, etc).
        
        Returns:
            True if enough time has passed since last visit and bot state allows it
        """
        # Don't trigger during revival or other critical states
        if not config.state_manager.can_visit_ardent():
            return False
        
        if self.last_visit_time == 0:
            return True
        
        elapsed = time.time() - self.last_visit_time
        return elapsed > self.ARDENT_INTERVAL
    
    def travel_to_ardent(self) -> bool:
        """
        Travel to Ardentmill (one-way).
        
        Opens menu, clicks button, confirms, and waits for map load.
        Does NOT return to original location.
        
        Returns:
            True if successfully traveled to Ardentmill
        """
        # Open the menu
        if not self.open():
            print(f"[{self.name}] Failed to open menu")
            return False
        
        # Click the ardent button
        if not self.click_ardent_button():
            print(f"[{self.name}] Failed to click ardent button")
            self.close()
            return False
        
        # Wait for confirmation dialog
        adaptive_sleep(timing.get('ui_transition'))
        
        # Click OK to confirm
        if not self.click_ok_button():
            print(f"[{self.name}] Failed to click OK button")
            self.close()
            return False
        
        # Wait for map to load
        if not self.wait_for_map_load():
            print(f"[{self.name}] Failed to load map")
            return False
        
        return True
    
    def return_from_ardent(self) -> bool:
        """
        Return from Ardentmill to previous location.
        
        Uses upward navigation and ardent key to return.
        
        Returns:
            True if successfully returned
        """
        key_delay = timing.get('key_down') * 4
        operational_press(self.ardent_key, 1, down_time=max(0.3, key_delay))
        operational_press('up', 2, down_time=max(0.2, timing.get('key_down') * 3))
        
        # Wait for return teleport
        if not self.wait_for_map_load():
            return False
        
        return True
    
    @utils.run_if_enabled
    def visit_ardent(self) -> bool:
        """
        Execute full Ardentmill visit sequence.
        
        Sets bot state, travels to Ardentmill, performs actions, and returns.
        This is the main entry point for scheduled ardent visits.
        
        Returns:
            True if visit completed successfully
        """
        print(f"[{self.name}] Starting ardent visit")
        
        # Set state to prevent other actions
        config.state_manager.set_state(BotState.ARDENT)
        
        try:
            # Travel to ardentmill
            if not self.travel_to_ardent():
                print(f"[{self.name}] Failed to travel to Ardentmill")
                self._abort_visit()
                return False
            
            # Check if visit should continue
            if not config.state_manager.can_visit_ardent():
                print(f"[{self.name}] Visit aborted - bot state changed")
                self._abort_visit()
                return False
            
            # Navigate and return
            if not self.return_from_ardent():
                print(f"[{self.name}] Failed to return from Ardentmill")
                self._abort_visit()
                return False
            
            # Success - update state (only if still in ARDENT, not overwriting REVIVING)
            config.bot.rune_active = False
            self.last_visit_time = time.time()
            if config.state_manager.state == BotState.ARDENT:
                config.state_manager.set_state(BotState.ENABLED)
            
            print(f"[{self.name}] Successfully completed ardent visit")
            return True
            
        except Exception as e:
            print(f"[{self.name}] Error during visit: {e}")
            self._abort_visit()
            return False
    
    def _abort_visit(self):
        """Clean up after a failed visit attempt.
        
        Only resets state to ENABLED if still in ARDENT state.
        This prevents overwriting critical states like REVIVING
        when death occurs during an ardent visit.
        """
        release_all_keys()
        self.close()
        if config.state_manager.state == BotState.ARDENT:
            config.state_manager.set_state(BotState.ENABLED)
    
    def reset_timer(self):
        """Reset the visit timer to current time."""
        self.last_visit_time = time.time()
    
    def ensure_closed(self) -> bool:
        """
        Ensure the Ardent window is closed.
        
        Checks if ARDENT_BUTTON is visible and closes the window if so.
        Use this to clean up stray windows that shouldn't be open.
        
        Returns:
            True if window is now closed (or was already closed)
        """
        # Move cursor safe and check for ardent button
        CursorSafety.move_cursor_safe()
        adaptive_sleep(timing.get('frame_stabilize'))
        
        result = self.detect_template(
            ARDENT_BUTTON,
            threshold=thresholds.ARDENT_BUTTON,
            move_cursor_safe=False  # Already moved
        )
        
        if result.found:
            print(f"[{self.name}] Found stray window open, closing...")
            return self.close()
        
        # Also check for OK dialog
        result = self.detect_template(
            ARDENT_OKAY,
            threshold=thresholds.ARDENT_OKAY,
            move_cursor_safe=False
        )
        
        if result.found:
            print(f"[{self.name}] Found stray confirmation dialog, closing...")
            return self.close()
        
        return True  # Already closed


# Singleton instance for easy access
ardent_window = ArdentWindow()
