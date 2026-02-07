"""
Game Interface System
======================

Provides a unified interface for detecting and managing in-game UI elements.
All game controllers inherit from GameInterface ABC to ensure consistent behavior.

These are in-game controllers (ESC menu, Cash Shop, Ardent travel, PIN entry,
Storage, Character Swap, Dailies, etc.), NOT application GUI components
(those live in src/gui/).

State Validation:
    Each controller declares a VALID_STATES set of BotState values where it
    can be activated. The base class enforces this check in open() so
    subclasses don't need ad-hoc blocking logic.

Usage:
    from src.game import Ardent, WindowState

    ardent = Ardent()

    if ardent.is_open():
        ardent.close()

    if ardent.open():
        # Window is now open
        pass

Available Controllers:
    - Ardent: Ardentmill travel menu (in-game only)
    - GameMenu: ESC / hamburger menu (in-game only)
    - CashShop: Cash Shop (from idle/town only)
    - GamePin: 2nd password PIN entry dialog
    - TownMenu: Town sidebar menu (storage, etc.)
"""

import time
import interception
from abc import ABC, abstractmethod
from enum import Enum, auto
from dataclasses import dataclass
from typing import Optional, Tuple, FrozenSet
import numpy as np

from src.common import config, utils
from src.common.timing import timing, adaptive_sleep
from src.common.bot_state import BotState


class WindowState(Enum):
    """Possible states for a window."""
    UNKNOWN = auto()     # State cannot be determined
    CLOSED = auto()      # Window is definitely closed
    OPENING = auto()     # Window is in transition to open
    OPEN = auto()        # Window is definitely open
    CLOSING = auto()     # Window is in transition to close
    BLOCKED = auto()     # Window cannot be opened (wrong game state, etc.)


@dataclass
class DetectionResult:
    """Result of a window detection attempt."""
    found: bool
    position: Optional[Tuple[int, int]] = None  # Position in frame coords
    confidence: float = 0.0
    template_name: str = ""


class CursorSafety:
    """
    Utility to move cursor out of the way before template detection.

    The cursor can cover UI elements and cause false negatives in detection.
    This class provides methods to temporarily move the cursor to a safe position.
    """

    # Safe positions (relative to capture window)
    SAFE_CORNERS = {
        'top_left': (50, 50),
        'top_right': (-50, 50),      # Negative means from right/bottom edge
        'bottom_left': (50, -50),
        'bottom_right': (-50, -50),
        'center': (0.5, 0.5),        # Fraction means relative to window size
    }

    @staticmethod
    def get_safe_position(corner: str = 'top_left') -> Tuple[int, int]:
        """
        Get absolute screen position for a safe cursor location.

        Args:
            corner: One of 'top_left', 'top_right', 'bottom_left', 'bottom_right', 'center'

        Returns:
            (x, y) screen coordinates
        """
        window = config.capture.window
        if window is None:
            return (100, 100)  # Fallback if no capture window

        offset = CursorSafety.SAFE_CORNERS.get(corner, (50, 50))

        if isinstance(offset[0], float):
            # Relative position (fraction of window size)
            x = int(window['left'] + window['width'] * offset[0])
            y = int(window['top'] + window['height'] * offset[1])
        else:
            # Absolute offset
            if offset[0] < 0:
                x = window['left'] + window['width'] + offset[0]
            else:
                x = window['left'] + offset[0]

            if offset[1] < 0:
                y = window['top'] + window['height'] + offset[1]
            else:
                y = window['top'] + offset[1]

        return (x, y)

    @staticmethod
    def move_cursor_safe(corner: str = 'top_left', delay: float = 0.05):
        """
        Move cursor to a safe position that won't cover UI elements.

        Args:
            corner: Safe corner to move to
            delay: Time to wait after moving (for position to register)
        """
        pos = CursorSafety.get_safe_position(corner)
        interception.move_to(pos[0], pos[1])
        if delay > 0:
            time.sleep(delay)


class GameInterface(ABC):
    """
    Abstract base class for in-game controllers (windows, menus, task screens).

    Implementations must define:
        - VALID_STATES: frozenset of BotState values where this controller can activate
        - _detect_open(): how to detect the window/UI is visible
        - _do_open(): how to perform the open action
        - _do_close(): how to perform the close action

    The base class enforces state validation in open() automatically.
    Subclasses should NOT implement their own blocking logic.
    """

    # Subclasses MUST override with a frozenset of allowed BotState values.
    # If empty, the window can be opened in any state (no restriction).
    VALID_STATES: FrozenSet[BotState] = frozenset()

    def __init__(self, name: str):
        """
        Initialize game interface.

        Args:
            name: Human-readable name for logging
        """
        self.name = name
        self._state = WindowState.UNKNOWN
        self._last_detection_time = 0
        self._detection_cache_ttl = 0.1  # Cache detection results for 100ms

    @property
    def state(self) -> WindowState:
        """Current window state."""
        return self._state

    @abstractmethod
    def _detect_open(self) -> DetectionResult:
        """
        Detect if the window is currently open.

        Must be implemented by subclasses.
        Should move cursor to safe position before detection if needed.

        Returns:
            DetectionResult with found=True if window is open
        """
        pass

    @abstractmethod
    def _do_open(self) -> bool:
        """
        Perform the actions to open this window.

        Must be implemented by subclasses.
        Should NOT verify the window opened - that's handled by open().
        Should NOT check state - that's handled by open() via VALID_STATES.

        Returns:
            True if open action was performed, False if failed
        """
        pass

    @abstractmethod
    def _do_close(self) -> bool:
        """
        Perform the actions to close this window.

        Must be implemented by subclasses.
        Should NOT verify the window closed - that's handled by close().

        Returns:
            True if close action was performed, False if failed
        """
        pass

    def _check_state(self) -> bool:
        """
        Check if the current bot state allows this window to be opened.

        Uses the VALID_STATES class variable. If VALID_STATES is empty,
        no restriction is applied (window can open in any state).

        Returns:
            True if the window can be opened, False if blocked
        """
        if not self.VALID_STATES:
            return True  # No restriction

        current = config.state_manager.state
        if current not in self.VALID_STATES:
            print(f"[{self.name}] Cannot open in {current.value} state "
                  f"(valid: {', '.join(s.value for s in self.VALID_STATES)})")
            self._state = WindowState.BLOCKED
            return False
        return True

    def is_open(self, use_cache: bool = True) -> bool:
        """
        Check if the window is currently open.

        Args:
            use_cache: If True, use cached result if recent enough

        Returns:
            True if window is detected as open
        """
        now = time.time()

        # Use cached result if recent
        if use_cache and (now - self._last_detection_time) < self._detection_cache_ttl:
            return self._state == WindowState.OPEN

        # Move cursor to safe position before detection
        CursorSafety.move_cursor_safe()
        adaptive_sleep(timing.get('frame_stabilize'))

        result = self._detect_open()
        self._last_detection_time = now

        if result.found:
            self._state = WindowState.OPEN
            return True
        else:
            self._state = WindowState.CLOSED
            return False

    def open(self, timeout: float = None, max_attempts: int = 3) -> bool:
        """
        Open the window with state validation and verification.

        Checks VALID_STATES before attempting to open. If the current
        bot state is not in VALID_STATES, returns False immediately.

        Args:
            timeout: Maximum time to wait for window to open (uses adaptive default if None)
            max_attempts: Maximum number of open attempts

        Returns:
            True if window is now open, False if failed or blocked
        """
        # State validation
        if not self._check_state():
            return False

        if timeout is None:
            timeout = timing.get('menu_open_wait') * 2

        # Already open?
        if self.is_open(use_cache=False):
            return True

        self._state = WindowState.OPENING

        for attempt in range(max_attempts):
            if not self._do_open():
                print(f"[{self.name}] Open action failed, attempt {attempt + 1}/{max_attempts}")
                adaptive_sleep(0.2)
                continue

            # Wait for window to appear
            if self.wait_until_open(timeout=timeout / max_attempts):
                self._state = WindowState.OPEN
                return True

            print(f"[{self.name}] Window didn't appear, attempt {attempt + 1}/{max_attempts}")

        self._state = WindowState.UNKNOWN
        return False

    def close(self, timeout: float = None, max_attempts: int = 3) -> bool:
        """
        Close the window with verification.

        Args:
            timeout: Maximum time to wait for window to close
            max_attempts: Maximum number of close attempts

        Returns:
            True if window is now closed, False if failed
        """
        if timeout is None:
            timeout = timing.get('menu_close_wait') * 2

        # Already closed?
        if not self.is_open(use_cache=False):
            self._state = WindowState.CLOSED
            return True

        self._state = WindowState.CLOSING

        for attempt in range(max_attempts):
            if not self._do_close():
                print(f"[{self.name}] Close action failed, attempt {attempt + 1}/{max_attempts}")
                adaptive_sleep(0.2)
                continue

            # Wait for window to disappear
            if self.wait_until_closed(timeout=timeout / max_attempts):
                self._state = WindowState.CLOSED
                return True

            print(f"[{self.name}] Window didn't close, attempt {attempt + 1}/{max_attempts}")

        self._state = WindowState.UNKNOWN
        return False

    def wait_until_open(self, timeout: float = 5.0, poll_interval: float = None) -> bool:
        """
        Wait for the window to be detected as open.

        Args:
            timeout: Maximum time to wait
            poll_interval: Time between detection attempts

        Returns:
            True if window detected as open within timeout
        """
        if poll_interval is None:
            poll_interval = timing.get('frame_stabilize') * 2

        start = time.time()
        while time.time() - start < timeout:
            if self.is_open(use_cache=False):
                return True
            time.sleep(poll_interval)

        return False

    def wait_until_closed(self, timeout: float = 5.0, poll_interval: float = None) -> bool:
        """
        Wait for the window to be detected as closed.

        Args:
            timeout: Maximum time to wait
            poll_interval: Time between detection attempts

        Returns:
            True if window detected as closed within timeout
        """
        if poll_interval is None:
            poll_interval = timing.get('frame_stabilize') * 2

        start = time.time()
        while time.time() - start < timeout:
            if not self.is_open(use_cache=False):
                return True
            time.sleep(poll_interval)

        return False

    def detect_template(self, template: np.ndarray, threshold: float = 0.75,
                        move_cursor_safe: bool = True) -> DetectionResult:
        """
        Helper to detect a template in the current frame.

        Args:
            template: Template image to search for
            threshold: Match threshold
            move_cursor_safe: Whether to move cursor out of the way first

        Returns:
            DetectionResult with match information
        """
        if move_cursor_safe:
            CursorSafety.move_cursor_safe()
            adaptive_sleep(timing.get('frame_stabilize'))

        frame = config.capture.frame
        if frame is None:
            return DetectionResult(found=False)

        matches = utils.multi_match(frame, template, threshold=threshold)

        if matches:
            best_match = min(matches, key=lambda p: p[0])  # Leftmost match
            return DetectionResult(
                found=True,
                position=best_match,
                confidence=threshold  # Note: multi_match doesn't return actual confidence
            )

        return DetectionResult(found=False)

    def click_template(self, template: np.ndarray, threshold: float = 0.75,
                       offset: Tuple[int, int] = (0, 0)) -> bool:
        """
        Find and click on a template in the current frame.

        Args:
            template: Template image to find and click
            threshold: Match threshold
            offset: Pixel offset from match position for click

        Returns:
            True if template was found and clicked
        """
        from src.common.vkeys import operational_click

        result = self.detect_template(template, threshold, move_cursor_safe=True)

        if not result.found or result.position is None:
            return False

        window = config.capture.window
        target = (
            round(result.position[0] + window['left'] + offset[0]),
            round(result.position[1] + window['top'] + offset[1])
        )

        operational_click(target, button='left')
        adaptive_sleep(timing.get('button_click_wait'))
        return True


# Import controller implementations for easy access
from src.game.ardent import Ardent, ardent
from src.game.game_menu import GameMenu, game_menu
from src.game.cash_shop import CashShop, cash_shop
from src.game.game_pin import GamePin, game_pin
from src.game.town_menu import TownMenu, town_menu
from src.game.character_swap import CharacterSwap, character_swap
from src.game.storage import Storage, storage
from src.game.dailies import Dailies, dailies
from src.game.world_map import WorldMap, world_map
from src.game.game_guide import GameGuide, game_guide

__all__ = [
    'WindowState',
    'DetectionResult',
    'CursorSafety',
    'GameInterface',
    'BotState',
    'Ardent',
    'ardent',
    'GameMenu',
    'game_menu',
    'CashShop',
    'cash_shop',
    'GamePin',
    'game_pin',
    'TownMenu',
    'town_menu',
    'CharacterSwap',
    'character_swap',
    'Storage',
    'storage',
    'Dailies',
    'dailies',
    'WorldMap',
    'world_map',
    'GameGuide',
    'game_guide',
]
