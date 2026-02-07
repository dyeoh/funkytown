"""
UI Interaction utilities for reliable menu and button interactions.
Provides verified clicks, template-based waiting, and robust UI state transitions.
"""

import time
import cv2
import numpy as np
from src.common import config, utils
from src.common.timing import timing, wait_with_timeout, verify_with_retry, adaptive_sleep


class UIInteraction:
    """
    Handles UI interactions with verification and adaptive timing.
    Ensures buttons are properly clicked and menus are properly opened/closed.
    """
    
    # Black screen detection thresholds
    _DARK_PIXEL_THRESHOLD = 15      # Pixel brightness below this = "dark"
    _BLACK_SCREEN_RATIO = 0.9       # Fraction of dark pixels to consider screen "black"
    _CLEAR_SCREEN_RATIO = 0.1       # Fraction below which screen is "clear"
    _BLACK_DETECT_TIMEOUT = 2       # Seconds to wait for black screen to appear
    
    @staticmethod
    def click_and_verify(position, template, threshold=0.75, max_attempts=3, 
                         click_button='left', verify_appears=True, search_region=None):
        """
        Click at a position and verify the action succeeded by checking for a template.
        
        :param position: (x, y) screen position to click
        :param template: Template image to verify (should appear or disappear after click)
        :param threshold: Template matching threshold
        :param max_attempts: Maximum click attempts
        :param click_button: 'left' or 'right' mouse button
        :param verify_appears: If True, verify template appears; if False, verify it disappears
        :param search_region: Optional (x, y, w, h) region to search in frame, or None for full frame
        :return: True if verification succeeded, False otherwise
        """
        from src.common.vkeys import operational_click
        
        for attempt in range(max_attempts):
            operational_click(position, button=click_button)
            
            # Wait for UI to update
            time.sleep(timing.get('button_click_wait'))
            
            # Verify the action
            if UIInteraction._verify_template(template, threshold, verify_appears, search_region):
                return True
            
            # Additional wait before retry
            if attempt < max_attempts - 1:
                time.sleep(timing.get('template_retry_delay'))
                print(f"[UI] Click verification failed, attempt {attempt + 1}/{max_attempts}")
        
        return False
    
    @staticmethod
    def _verify_template(template, threshold, should_exist, search_region=None):
        """Check if template exists (or doesn't exist) in current frame."""
        frame = config.capture.frame
        if frame is None:
            return False
        
        # Apply search region if specified
        if search_region is not None:
            x, y, w, h = search_region
            frame = frame[y:y+h, x:x+w]
        
        matches = utils.multi_match(frame, template, threshold=threshold)
        exists = len(matches) > 0
        
        return exists == should_exist
    
    @staticmethod
    def wait_for_template(template, threshold=0.75, timeout=None, should_appear=True, 
                          search_region=None, poll_interval=None):
        """
        Wait for a template to appear or disappear in the frame.
        
        :param template: Template image to search for
        :param threshold: Template matching threshold
        :param timeout: Maximum time to wait (uses adaptive default if None)
        :param should_appear: If True, wait for template to appear; if False, wait for it to disappear
        :param search_region: Optional (x, y, w, h) region to search
        :param poll_interval: Time between checks (uses adaptive default if None)
        :return: True if condition met within timeout, False otherwise
        """
        if timeout is None:
            timeout = timing.get('menu_open_wait') * 3
        
        if poll_interval is None:
            poll_interval = timing.get('frame_stabilize')
        
        def check_condition():
            return UIInteraction._verify_template(template, threshold, should_appear, search_region)
        
        return wait_with_timeout(check_condition, timeout, poll_interval)
    
    @staticmethod
    def find_and_click(template, threshold=0.75, click_offset=(0, 0), max_attempts=3,
                       click_button='left', search_region=None):
        """
        Find a template in the frame and click on it.
        
        :param template: Template image to find
        :param threshold: Template matching threshold
        :param click_offset: (dx, dy) offset from matched position
        :param max_attempts: Maximum attempts to find the template
        :param click_button: 'left' or 'right' mouse button
        :param search_region: Optional (x, y, w, h) region to search
        :return: Tuple (success, position) where position is the click location or None
        """
        from src.common.vkeys import operational_click
        
        for attempt in range(max_attempts):
            frame = config.capture.frame
            if frame is None:
                time.sleep(timing.get('frame_stabilize'))
                continue
            
            # Apply search region
            offset_x, offset_y = 0, 0
            if search_region is not None:
                x, y, w, h = search_region
                frame = frame[y:y+h, x:x+w]
                offset_x, offset_y = x, y
            
            matches = utils.multi_match(frame, template, threshold=threshold)
            
            if matches:
                # Get the match closest to the specified offset (or first match)
                match_pos = min(matches, key=lambda p: p[0]) if len(matches) > 1 else matches[0]
                
                # Calculate click position
                target = (
                    round(match_pos[0] + offset_x + config.capture.window['left'] + click_offset[0]),
                    round(match_pos[1] + offset_y + config.capture.window['top'] + click_offset[1])
                )
                
                operational_click(target, button=click_button)
                return True, target
            
            if attempt < max_attempts - 1:
                time.sleep(timing.get('template_retry_delay'))
        
        return False, None
    
    @staticmethod
    def close_all_windows(templates=None, max_esc_presses=3):
        """
        Close all open windows by pressing ESC and optionally verifying they're closed.
        
        :param templates: List of window templates to verify are closed, or None to just press ESC
        :param max_esc_presses: Maximum number of ESC presses
        :return: True if all specified windows were closed (or templates is None)
        """
        from src.common.vkeys import operational_press, release_all_keys
        
        release_all_keys()
        time.sleep(timing.get('input_registration'))
        
        for _ in range(max_esc_presses):
            operational_press('esc', 1, down_time=0.15)
            time.sleep(timing.get('menu_close_wait'))
            
            # If no templates specified, just press ESC
            if templates is None:
                continue
            
            # Check if all templates have disappeared
            all_closed = True
            for template in templates:
                if UIInteraction._verify_template(template, 0.75, should_exist=True):
                    all_closed = False
                    break
            
            if all_closed:
                return True
        
        return templates is None
    
    @staticmethod
    def wait_for_map_load(timeout=10, menu_template=None):
        """
        Wait for a map transition to complete (black screen to clear and menu to appear).
        
        :param timeout: Maximum time to wait
        :param menu_template: Template to verify map is loaded (e.g., menu icon)
        :return: True if map loaded successfully, False if timed out
        """
        # Phase 1: Wait for black screen to appear (if transitioning)
        black_start = time.time()
        saw_black = False
        
        while time.time() - black_start < UIInteraction._BLACK_DETECT_TIMEOUT:
            frame = config.capture.frame
            if frame is not None:
                gray = cv2.cvtColor(frame, cv2.COLOR_BGR2GRAY)
                height, width = gray.shape
                if np.count_nonzero(gray < UIInteraction._DARK_PIXEL_THRESHOLD) / height / width > UIInteraction._BLACK_SCREEN_RATIO:
                    saw_black = True
                    break
            time.sleep(0.1)
        
        # Phase 2: Wait for black screen to clear
        if saw_black:
            clear_start = time.time()
            while time.time() - clear_start < timeout:
                frame = config.capture.frame
                if frame is not None:
                    gray = cv2.cvtColor(frame, cv2.COLOR_BGR2GRAY)
                    height, width = gray.shape
                    if np.count_nonzero(gray < UIInteraction._DARK_PIXEL_THRESHOLD) / height / width < UIInteraction._CLEAR_SCREEN_RATIO:
                        break
                time.sleep(0.1)
        
        # Phase 3: Wait for menu template if specified
        if menu_template is not None:
            return UIInteraction.wait_for_template(
                menu_template, 
                threshold=0.8, 
                timeout=timeout,
                should_appear=True
            )
        
        # Extra stabilization time
        time.sleep(timing.get('frame_stabilize') * 2)
        return True
    
    @staticmethod
    def press_key_until_template(key, template, threshold=0.75, max_presses=5, 
                                  should_appear=True, press_delay=None):
        """
        Press a key repeatedly until a template appears or disappears.
        
        :param key: Key to press
        :param template: Template to check for
        :param threshold: Template matching threshold
        :param max_presses: Maximum number of key presses
        :param should_appear: If True, wait for template to appear; if False, wait for it to disappear
        :param press_delay: Delay after each press (uses adaptive default if None)
        :return: True if condition met, False if max_presses exceeded
        """
        from src.common.vkeys import operational_press
        
        if press_delay is None:
            press_delay = timing.get('menu_open_wait')
        
        for _ in range(max_presses):
            operational_press(key, 1, down_time=0.2)
            time.sleep(press_delay)
            
            if UIInteraction._verify_template(template, threshold, should_appear):
                return True
        
        return False


# Convenience functions for common operations
def verified_click(position, success_template, threshold=0.75, verify_appears=True):
    """Convenience function for click_and_verify with common defaults."""
    return UIInteraction.click_and_verify(
        position, success_template, threshold=threshold, 
        verify_appears=verify_appears
    )


def find_click(template, threshold=0.75):
    """Convenience function for find_and_click with common defaults."""
    return UIInteraction.find_and_click(template, threshold=threshold)


def wait_template(template, timeout=5, should_appear=True):
    """Convenience function for wait_for_template with common defaults."""
    return UIInteraction.wait_for_template(
        template, timeout=timeout, should_appear=should_appear
    )
