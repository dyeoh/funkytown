"""
Ardent Controller
==================

Controller for the Ardentmill travel menu.
Handles detection, opening, closing, and travel to/from Ardentmill.

The Ardent menu can only be opened while the bot is actively running
(ENABLED or ARDENT states).
"""

import time

import numpy as np

from src.common import config, utils
from src.common.bot_state import BotState
from src.common.interfaces import Configurable
from src.common.templates import load_template, thresholds
from src.common.step_timer import timed
from src.common.timing import adaptive_sleep, timing, ui_speed, wait_with_timeout
from src.common.ui_interfaces import CursorSafety, DetectionResult, WindowInterface
from src.common.vkeys import operational_click, operational_press, release_all_keys

# Templates for Ardent window detection
ARDENT_BUTTON = load_template('ui/game/window/ardent/ardent.png')
ARDENT_OKAY = load_template('ui/game/window/ardent/ardent-okay.png')
MENU_ICON = load_template('ui/game/quickslot/menu_icon.png')

RETURN_TIMEOUT_SEC = 10.0   # Up on the Exit portal -> back on the farming map
CLOSE_TIMEOUT_SEC = 3.0     # split across close attempts (1.5 s each)
OPEN_WAIT_SEC = 1.5         # key press -> Ardent window seen, per attempt (the key toggles it)
OPEN_ATTEMPTS = 2
OKAY_WAIT_SEC = 1.5         # Ardent button click -> OK dialog seen
OKAY_POLL_SEC = 0.05
MINIMAP_CHANGED_DIFF = 25   # mean abs pixel diff: a different map's minimap


class Ardent(WindowInterface, Configurable):
    """
    Controller for the Ardentmill travel menu.

    States:
        CLOSED: No ardent menu visible
        OPEN: Ardent button menu is visible
        CONFIRMING: OK button dialog is visible

    Usage:
        ardent = Ardent()

        # Check if menu is open
        if ardent.is_open():
            print("Ardent menu is showing")

        # Open the menu
        if ardent.open():
            # Click the travel button
            ardent.travel_to_ardent()

        # Full travel sequence
        ardent.visit_ardent()  # Opens, travels, waits, returns
    """

    # Ardent can only be opened while the bot is actively running
    VALID_STATES = frozenset({BotState.ENABLED, BotState.ARDENT})

    DEFAULT_CONFIG = {
        'Ardentmill': 'b',  # Key to toggle ardent menu
    }

    # Time between ardent trips in seconds (30.5 minutes)
    ARDENT_INTERVAL = 30.5 * 60

    def __init__(self):
        """Initialize the Ardent controller with both interfaces."""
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

    def _detect(self) -> DetectionResult:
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
        """Press the ardent key to open the menu (not when it is up already).

        The key toggles the window: a retry pressing it again after a slow
        render would close it, so check first. No fixed wait after the
        press; open() polls for the window.
        """
        if self.is_open(use_cache=False):
            return True
        release_all_keys()
        adaptive_sleep(timing.get('frame_stabilize'))

        key_delay = timing.get('key_down') * 3
        operational_press(self.ardent_key, 1, down_time=max(0.2, key_delay))
        return True

    def _do_close(self) -> bool:
        """Press ESC to close the menu."""
        release_all_keys()
        adaptive_sleep(timing.get('frame_stabilize'))

        # operational_press: plain press() is a no-op outside ENABLED, and a
        # visit runs in the ARDENT state, so the window never closed
        operational_press('esc', 1, down_time=max(0.1, timing.get('key_down')))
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

    def wait_for_okay(self, timeout: float = OKAY_WAIT_SEC) -> DetectionResult:
        """Poll for the OK confirmation dialog; its detection, or not found after ``timeout``."""
        deadline = time.perf_counter() + timeout
        result = DetectionResult(found=False)
        while time.perf_counter() < deadline:
            result = self.detect_template(ARDENT_OKAY, threshold=thresholds.ARDENT_OKAY)
            if result.found:
                return result
            time.sleep(OKAY_POLL_SEC)
        return result

    def click_ok_button(self, result: DetectionResult | None = None) -> bool:
        """
        Click the OK confirmation button.

        Args:
            result: a fresh ARDENT_OKAY detection to click (detects again if None)

        Returns:
            True if button was found and clicked
        """
        if result is None:
            result = self.detect_template(ARDENT_OKAY, threshold=thresholds.ARDENT_OKAY)

        if not result.found or result.position is None:
            return False

        window = config.capture.window
        target = (
            round(result.position[0] + window['left']),
            round(result.position[1] + window['top'])
        )

        operational_click(target, button='left')

        # Don't wait here - wait_for_map_load handles the teleport
        return True

    def wait_for_map_load(self, timeout: float = None) -> bool:
        """
        Wait for map to load after teleporting.

        Two-phase detection to prevent false positives:
        1. Wait for black screen to APPEAR (confirms teleport started)
        2. Wait for black screen to CLEAR (map rendering)
        3. Wait for menu icon (map fully loaded and interactive)
        """
        if timeout is None:
            timeout = max(10, min(25, timing.get('teleport_wait') * 2))

        # Lazy import to avoid circular dependency
        from src.modules.notifier import is_black_screen, wait_black_screen
        poll_interval = timing.get('frame_stabilize')
        start_time = time.time()

        # Phase 1: Wait for black screen to APPEAR (teleport starting)
        appear_timeout = min(timeout * 0.4, 5)

        def _check_black():
            frame = config.capture.frame
            return frame is not None and is_black_screen(frame, threshold=0.5, require_flat=True)

        print(f"[{self.name}] Waiting for teleport...")
        saw_black = wait_with_timeout(_check_black, appear_timeout, poll_interval)

        if not saw_black:
            print(f"[{self.name}] No black screen within {appear_timeout:.1f}s - "
                  "teleport may not have triggered")
            return False

        print(f"[{self.name}] Black screen detected after {time.time() - start_time:.2f}s")

        # Phase 2: Wait for black screen to CLEAR
        remaining = max(timeout - (time.time() - start_time), 5)
        if not wait_black_screen(timeout=remaining):
            print(f"[{self.name}] Black screen clear timeout")
            return False

        print(f"[{self.name}] Black screen cleared")

        # Phase 3: Wait for menu icon (map fully loaded)
        icon_timeout = max(timeout - (time.time() - start_time), 5)
        if not self._wait_for_menu_icon(timeout=icon_timeout):
            print(f"[{self.name}] Menu icon timeout - map may not be fully loaded")
            return False

        print(f"[{self.name}] Map loaded successfully")
        adaptive_sleep(timing.get('ui_transition'))
        return True

    def _wait_for_menu_icon(self, timeout: float = 10) -> bool:
        """Wait for menu icon to appear, indicating map is loaded."""
        # Move cursor out of the way once at start
        CursorSafety.move_cursor_safe()

        def check_menu_icon() -> bool:
            matches = utils.multi_match_scaled(
                config.capture.frame,
                MENU_ICON,
                threshold=thresholds.MENU_ICON
            )
            return bool(matches)

        return wait_with_timeout(check_menu_icon, timeout, timing.get('template_retry_delay'))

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
        Checks state before each major step to abort if death occurred.

        Returns:
            True if successfully traveled to Ardentmill
        """
        # Check state before pressing any keys (guard against death during setup)
        if not config.state_manager.can_visit_ardent():
            print(f"[{self.name}] Aborting travel — state changed to {config.state_manager.state.value}")
            return False

        # Open the menu
        with timed('Ardent: open'):
            opened = self.open(timeout=OPEN_WAIT_SEC * OPEN_ATTEMPTS, max_attempts=OPEN_ATTEMPTS)
        if not opened:
            print(f"[{self.name}] Failed to open menu")
            return False

        # Re-check state after open (death may have occurred during menu open)
        if not config.state_manager.can_visit_ardent():
            print(f"[{self.name}] Aborting travel — state changed to {config.state_manager.state.value}")
            self.close()
            return False

        # Click the ardent button, then wait for the confirmation dialog
        with timed('Ardent: button -> OK dialog'):
            if not self.click_ardent_button():
                print(f"[{self.name}] Failed to click ardent button")
                self.close()
                return False
            okay = self.wait_for_okay()

        # Re-check state before OK click (death may have occurred during transition)
        if not config.state_manager.can_visit_ardent():
            print(f"[{self.name}] Aborting — state changed to {config.state_manager.state.value}")
            self.close()
            return False

        # Click OK to confirm
        if not self.click_ok_button(okay if okay.found else None):
            print(f"[{self.name}] Failed to click OK button")
            self.close()
            return False

        # Wait for map to load
        with timed('Ardent: teleport'):
            loaded = self.wait_for_map_load()
        if not loaded:
            print(f"[{self.name}] Failed to load map")
            return False

        return True

    def return_from_ardent(self, max_attempts: int = 3) -> bool:
        """
        Return from Ardentmill to previous location.

        v255: the player arrives on Ardentmill's Exit portal with the
        Production Skill window still open; the window blocks the portal, so
        close it and press up. (Pressing the ardent key here only reopens the
        window.) Retries if teleport doesn't trigger.
        """
        for attempt in range(max_attempts):
            if attempt > 0:
                print(f"[{self.name}] Return attempt {attempt + 1}/{max_attempts}")

            if not self.ensure_closed():
                print(f"[{self.name}] Production Skill window still open")
            adaptive_sleep(timing.get('frame_stabilize'))

            # The return's black screen can come and go before a black-screen
            # wait starts, so judge by the minimap no longer being Ardentmill's.
            ardentmill = self._minimap_snapshot()
            operational_press('up', 2, down_time=max(0.2, timing.get('key_down') * 3))

            if self._wait_left_map(ardentmill, RETURN_TIMEOUT_SEC):
                print(f"[{self.name}] Left Ardentmill")
                self._wait_for_menu_icon(timeout=RETURN_TIMEOUT_SEC)
                return True

            print(f"[{self.name}] Return teleport not detected")

        return False

    @staticmethod
    def _minimap_snapshot():
        """The minimap crop of the latest frame (capture updates it every frame)."""
        latest = getattr(config.capture, 'minimap', None) or {}
        sample = latest.get('minimap')
        return None if sample is None else sample.copy()

    def _wait_left_map(self, before, timeout: float) -> bool:
        """True once the minimap stops looking like BEFORE (a different map loaded)."""
        def changed() -> bool:
            now = self._minimap_snapshot()
            if before is None or now is None:
                return False
            return self._other_map(now, before)

        return wait_with_timeout(changed, timeout, timing.get('frame_stabilize'))

    @utils.run_if_enabled
    def visit_ardent(self) -> bool:
        """Full Ardentmill visit (see _visit_ardent), its input waits at the UI multiplier.

        The bot stands still on the farming map while it opens the window, so
        the profile's slack (3.5x on the VMs) was time to die in.
        """
        with ui_speed():
            return self._visit_ardent()

    def _visit_ardent(self) -> bool:
        """
        Execute full Ardentmill visit sequence.

        Sets bot state, travels to Ardentmill, performs actions, and returns.
        This is the main entry point for scheduled ardent visits.

        Returns:
            True if visit completed successfully
        """
        print(f"[{self.name}] Starting ardent visit")
        started = time.perf_counter()

        # Only set ARDENT if still ENABLED — prevent overwriting REVIVING
        if config.state_manager.state != BotState.ENABLED:
            print(f"[{self.name}] Aborted — state is {config.state_manager.state.value}, not ENABLED")
            return False
        config.state_manager.set_state(BotState.ARDENT)
        farm_map = self._minimap_snapshot()

        try:
            # Travel to ardentmill
            if not self.travel_to_ardent():
                print(f"[{self.name}] Failed to travel to Ardentmill")
                self._abort_visit(farm_map)
                return False

            # Check if visit should continue
            if not config.state_manager.can_visit_ardent():
                print(f"[{self.name}] Visit aborted - bot state changed")
                self._abort_visit(farm_map)
                return False

            # Close any stray windows before returning
            self.ensure_closed()

            # Navigate and return
            with timed('Ardent: return'):
                returned = self.return_from_ardent()
            if not returned:
                print(f"[{self.name}] Failed to return from Ardentmill")
                self._abort_visit(farm_map)
                return False

            # Success - update state (only if still in ARDENT, not overwriting REVIVING)
            config.bot.rune_active = False
            self.last_visit_time = time.time()
            if config.state_manager.state == BotState.ARDENT:
                self._farm_again()

            print(f"[{self.name}] Successfully completed ardent visit "
                  f"({time.perf_counter() - started:.1f} s)")
            return True

        except Exception as e:
            print(f"[{self.name}] Error during visit: {e}")
            self._abort_visit(farm_map)
            return False

    @staticmethod
    def _farm_again():
        config.notifier.farm_again('Ardent')    # it also waits out a slow loading screen

    def _abort_visit(self, farm_map):
        """Clean up after a failed visit attempt.

        Uses verified close for Ardent windows, then generic ESC cascade
        for any remaining stray windows (e.g. Production Skill opened
        during failed travel). Only farms again if still in ARDENT state,
        to avoid overwriting REVIVING, and only on the map the visit left
        from (FARM_MAP, its minimap): else one more try at the portal, then
        the World Map.
        """
        release_all_keys()
        self.close_with_verification(max_presses=5)

        # Generic cleanup: ESC cascade for non-Ardent windows
        for _ in range(3):
            operational_press('esc', 1, down_time=0.3)
            time.sleep(0.3)

        # Reset timer to prevent immediate re-trigger after failure
        self.last_visit_time = time.time()

        if config.state_manager.state != BotState.ARDENT:
            return
        if farm_map is None or self._shows(farm_map):
            self._farm_again()
            return
        print(f"[{self.name}] Not on the farming map after a failed visit")
        self.return_from_ardent(max_attempts=1)
        if config.state_manager.state != BotState.ARDENT:
            return
        if self._shows(farm_map):
            self._farm_again()
            return
        from src.modules.farm_start import farm_start
        farm_start.resume_farming('Ardent')

    def _shows(self, minimap) -> bool:
        """True if the minimap on screen is the map of MINIMAP."""
        now = self._minimap_snapshot()
        return now is not None and not self._other_map(now, minimap)

    @staticmethod
    def _other_map(now, before) -> bool:
        if now.shape != before.shape:
            return True
        return bool(np.abs(now.astype(np.int16) - before.astype(np.int16)).mean() > MINIMAP_CHANGED_DIFF)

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
            # generous per-attempt wait: a second ESC on an already-closing
            # window opens the v255 game MENU, which then swallows the return
            return self.close(timeout=CLOSE_TIMEOUT_SEC, max_attempts=2)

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


# Singleton instance
ardent = Ardent()
