"""
Window Interface System
========================

Provides a unified interface for detecting and managing game windows/menus.
All windows inherit from WindowInterface ABC to ensure consistent behavior.

Usage:
    from src.gui.windows import ArdentWindow, WindowState
    
    ardent = ArdentWindow()
    
    if ardent.is_open():
        ardent.close()
    
    if ardent.open():
        # Window is now open
        pass

Available Windows:
    - ArdentWindow: Ardentmill travel menu (in-game only)
"""

import time
import interception
from abc import ABC, abstractmethod
from enum import Enum, auto
from dataclasses import dataclass
from typing import Optional, Tuple, Callable, List
import numpy as np

from src.common import config, utils
from src.common.timing import timing, adaptive_sleep
from src.common.templates import load_template


class WindowState(Enum):
    """Possible states for a window."""
    UNKNOWN = auto()     # State cannot be determined
    CLOSED = auto()      # Window is definitely closed
    OPENING = auto()     # Window is in transition to open
    OPEN = auto()        # Window is definitely open
    CLOSING = auto()     # Window is in transition to close
    BLOCKED = auto()     # Window cannot be opened (wrong game state, etc.)


class GameContext(Enum):
    """Game contexts where windows may behave differently."""
    IN_GAME_TOWN = auto()      # Safe zone, can open most menus
    IN_GAME_HUNTING = auto()   # Combat zone, limited menu access
    CASH_SHOP = auto()         # Cash shop open
    LOGIN_SCREEN = auto()      # At login/character select
    LOADING = auto()           # Map transition
    UNKNOWN = auto()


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
    
    @staticmethod
    def with_safe_cursor(func: Callable, corner: str = 'top_left') -> Callable:
        """
        Decorator that moves cursor to safe position before executing function.
        
        Usage:
            @CursorSafety.with_safe_cursor
            def detect_something():
                # Cursor is now in safe position
                return template_match()
        """
        def wrapper(*args, **kwargs):
            CursorSafety.move_cursor_safe(corner)
            return func(*args, **kwargs)
        return wrapper


class WindowInterface(ABC):
    """
    Abstract base class for game windows/menus.
    
    Implementations must define how to detect, open, and close the window.
    Provides common utilities for state management and detection.
    """
    
    def __init__(self, name: str):
        """
        Initialize window interface.
        
        Args:
            name: Human-readable window name for logging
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
    
    @abstractmethod
    def get_valid_contexts(self) -> List[GameContext]:
        """
        Return list of game contexts where this window can be opened.
        
        Returns:
            List of valid GameContext values
        """
        pass
    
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
        Open the window with verification.
        
        Args:
            timeout: Maximum time to wait for window to open (uses adaptive default if None)
            max_attempts: Maximum number of open attempts
        
        Returns:
            True if window is now open, False if failed
        """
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


# Import window implementations for easy access
from src.gui.windows.ardent_window import ArdentWindow, ardent_window
from src.gui.windows.game_menu_window import GameMenuWindow, game_menu_window
from src.gui.windows.cash_shop_window import CashShopWindow, cash_shop_window

__all__ = [
    'WindowState',
    'GameContext', 
    'DetectionResult',
    'CursorSafety',
    'WindowInterface',
    'ArdentWindow',
    'ardent_window',
    'GameMenuWindow',
    'game_menu_window',
    'CashShopWindow',
    'cash_shop_window',
]
