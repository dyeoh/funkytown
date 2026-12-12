"""
UI Interface System
===================

Provides base classes for all UI elements (windows and screens) in the application.

These interfaces are used by both in-game controllers (src/game/) and login flow
controllers (src/login/) to ensure consistent behavior across all UI interactions.

Architecture:
    UIInterface (ABC)
    ├── WindowInterface (for popup windows/dialogs)
    └── ScreenInterface (for full-screen states)

WindowInterface vs ScreenInterface:
    - WindowInterface: Popups that **open** and **close** over the current screen
      Examples: Ardent dialog, PIN entry, Storage, TownMenu, CharacterSwap
      Operations: open(), close(), is_open()

    - ScreenInterface: Full-screen states that are **mutually exclusive**
      Examples: Login screen, Channel select, Character select, Cash Shop, World Map
      Operations: is_active(), wait_for_screen()
      Note: Screens transition to each other; you don't "open" a screen

State Validation:
    Each controller declares a VALID_STATES set of BotState values where it
    can be activated. The base class enforces this check automatically so
    subclasses don't need ad-hoc blocking logic.

Usage:
    from src.common.ui_interfaces import WindowInterface, ScreenInterface

    class MyWindow(WindowInterface):
        VALID_STATES = frozenset({BotState.IDLE, BotState.ENABLED})

        def _detect(self) -> DetectionResult:
            # Detect if window is visible
            pass

        def _do_open(self) -> bool:
            # Perform open action
            pass

        def _do_close(self) -> bool:
            # Perform close action
            pass

    class MyScreen(ScreenInterface):
        VALID_STATES = frozenset({BotState.LOGIN})

        def _detect(self) -> DetectionResult:
            # Detect if screen is active
            pass
"""

import time
from abc import ABC, abstractmethod
from dataclasses import dataclass

import cv2
import numpy as np

from src.common import config, utils
from src.common.bot_state import BotState
from src.common.timing import adaptive_sleep, timing


# ---------------------------------------------------------------------------
# DetectionResult — canonical definition (used by all UI controllers)
# ---------------------------------------------------------------------------
@dataclass
class DetectionResult:
    """Result of a UI detection attempt."""
    found: bool
    position: tuple[int, int] | None = None  # Position in frame coords
    confidence: float = 0.0
    template_name: str = ""
    scale: float = 1.0  # Scale factor the template matched at (see detect_template)


# ---------------------------------------------------------------------------
# CursorSafety — move cursor out of the way before template detection
# ---------------------------------------------------------------------------
class CursorSafety:
    """
    Utility to move cursor out of the way before template detection.

    The cursor can cover UI elements and cause false negatives in detection.
    """

    SAFE_CORNERS = {
        'top_left': (50, 50),
        'top_right': (-50, 50),
        'bottom_left': (50, -50),
        'bottom_right': (-50, -50),
        'center': (0.5, 0.5),
    }

    _MIN_INTERVAL = 0.3  # Don't move cursor more often than this (seconds)
    _last_move_time = 0.0

    @staticmethod
    def get_safe_position(corner: str = 'top_left') -> tuple[int, int]:
        """Get absolute screen position for a safe cursor location."""
        window = config.capture.window
        if window is None:
            return (100, 100)

        offset = CursorSafety.SAFE_CORNERS.get(corner, (50, 50))

        if isinstance(offset[0], float):
            x = int(window['left'] + window['width'] * offset[0])
            y = int(window['top'] + window['height'] * offset[1])
        else:
            x = (window['left'] + window['width'] + offset[0] if offset[0] < 0
                 else window['left'] + offset[0])
            y = (window['top'] + window['height'] + offset[1] if offset[1] < 0
                 else window['top'] + offset[1])

        return (x, y)

    @staticmethod
    def move_cursor_safe(corner: str = 'top_left', delay: float | None = None) -> bool:
        """Move cursor to a safe position that won't cover UI elements.

        Returns True when the cursor was moved; the caller's next frame is
        then a fresh one (waited for here, up to FRESH_FRAME_MAX_S). No move,
        no wait: the cursor is already parked there, or a move happened in
        the last _MIN_INTERVAL (rate limit, so tight loops don't fight the
        user for the cursor).

        :param delay: fixed sleep after a move instead of the fresh-frame wait.
        """
        now = time.time()
        if now - CursorSafety._last_move_time < CursorSafety._MIN_INTERVAL:
            return False

        from src.common.vkeys import cursor_position, mouse_blocked, mouse_move_to
        if mouse_blocked():   # another thread owns the mouse (Lie Detector starburst)
            return False
        pos = CursorSafety.get_safe_position(corner)
        if cursor_position() == tuple(pos):
            return False
        capture = config.capture
        before = capture.frame if capture is not None else None   # snapshot BEFORE the move
        mouse_move_to(pos[0], pos[1])
        CursorSafety._last_move_time = time.time()
        if delay is not None:
            if delay > 0:
                time.sleep(delay)
        else:
            time.sleep(MOVE_SETTLE_S)   # let the guest apply the move before its next image
            wait_fresh_frame(before=before)
        return True


MOVE_SETTLE_S = 0.02         # cursor move -> the guest has applied it
FRESH_FRAME_MAX_S = 0.15     # the old fixed settle (50 ms + frame_stabilize), now only the cap
FRESH_FRAME_POLL_S = 0.005
SLOW_DETECTION_S = 0.3       # log a single template detection slower than this


def wait_fresh_frame(max_s: float = FRESH_FRAME_MAX_S, before=None) -> bool:
    """Wait until the capture holds a newer image than ``before`` (default: now), capped.

    Pass the frame read before an action, so an image captured between the
    action and this call does not count as new by mistake. True if one came.
    """
    capture = config.capture
    if capture is None:
        return False
    current = before if before is not None else capture.frame
    deadline = time.perf_counter() + max_s
    while time.perf_counter() < deadline:
        if capture.frame is not current:
            return True
        time.sleep(FRESH_FRAME_POLL_S)
    return False


class UIInterface(ABC):
    """
    Abstract base class for all UI elements (windows and screens).

    Provides shared functionality:
        - Template detection and clicking
        - State validation (VALID_STATES)
        - Detection caching
        - Cursor safety

    Implementations must define:
        - VALID_STATES: frozenset of BotState values where this UI can be activated
        - _detect(): how to detect if this UI element is visible
    """

    # Subclasses MUST override with a frozenset of allowed BotState values.
    # If empty, the UI can be activated in any state (no restriction).
    VALID_STATES: frozenset[BotState] = frozenset()

    def __init__(self, name: str):
        """
        Initialize UI interface.

        Args:
            name: Human-readable name for logging
        """
        self.name = name
        self._last_detection_time = 0
        self._detection_cache_ttl = 0.1  # Cache detection results for 100ms
        self._is_visible = False

    @abstractmethod
    def _detect(self) -> DetectionResult:
        """
        Detect if this UI element is currently visible.

        Must be implemented by subclasses.
        Should move cursor to safe position before detection if needed.

        Returns:
            DetectionResult with found=True if UI element is visible
        """
        pass

    def _check_state(self) -> bool:
        """
        Check if the current bot state allows this UI to be activated.

        Uses the VALID_STATES class variable. If VALID_STATES is empty,
        no restriction is applied (UI can activate in any state).

        Returns:
            True if the UI can be activated, False if blocked
        """
        if not self.VALID_STATES:
            return True  # No restriction

        current = config.state_manager.state
        if current not in self.VALID_STATES:
            print(f"[{self.name}] Cannot activate in {current.value} state "
                  f"(valid: {', '.join(s.value for s in self.VALID_STATES)})")
            return False
        return True

    def detect_template(self, template: np.ndarray, threshold: float = 0.75,
                        move_cursor_safe: bool = True) -> DetectionResult:
        """
        Helper to detect a template in the current frame.

        Args:
            template: Template image to search for
            threshold: Match threshold
            move_cursor_safe: Whether to move cursor out of the way first

        Returns:
            DetectionResult with match information. `scale` reflects
            scale_y (the vertical resize factor applied to the template
            to match the window's current size — see Capture.window,
            capture.py; the template is resized by both scale_x/scale_y,
            but only scale_y is carried in the result, since callers
            that need it use it for vertical pixel-offset math).
        """
        if move_cursor_safe:
            CursorSafety.move_cursor_safe()   # waits for a fresh frame only if it moved

        started = time.perf_counter()
        frame = config.capture.frame
        if frame is None:
            return DetectionResult(found=False)

        window = config.capture.window
        scale_y = window.get('scale_y', 1.0)
        template = utils.scale_template(template)

        if template.shape[0] > frame.shape[0] or template.shape[1] > frame.shape[1]:
            return DetectionResult(found=False)

        # scale=False: already scaled above (we need the scaled shape for the
        # size guard). Letting it scale again would square the scale factor.
        matches = utils._multi_match_scored(frame, template, threshold=threshold,
                                            scale=False)

        elapsed = time.perf_counter() - started
        if elapsed > SLOW_DETECTION_S:
            print(f"[{self.name}] slow detection: {elapsed:.2f} s "
                  f"(template {template.shape[1]}x{template.shape[0]})")

        if matches:
            best_x, best_y, best_score = matches[0]  # Best-scoring match (already sorted)
            return DetectionResult(
                found=True,
                position=(best_x, best_y),
                confidence=best_score,
                scale=scale_y
            )

        return DetectionResult(found=False)

    def click_template(self, template: np.ndarray, threshold: float = 0.75,
                       offset: tuple[int, int] = (0, 0)) -> bool:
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
        # OFFSET is authored in reference pixels, like the template itself.
        offset_x, offset_y = utils.scale_offset(offset[0], offset[1])
        target = (
            round(result.position[0] + window['left'] + offset_x),
            round(result.position[1] + window['top'] + offset_y)
        )

        operational_click(target, button='left')
        adaptive_sleep(timing.get('button_click_wait'))
        return True


class WindowInterface(UIInterface):
    """
    Base class for popup windows and dialogs that open and close.

    Windows are UI elements that overlay the current screen. They can be opened
    and closed, and multiple windows can theoretically be open simultaneously
    (though in practice, most games only allow one at a time).

    Examples:
        - Ardent travel dialog
        - PIN entry popup
        - Storage window
        - Town menu sidebar
        - Character swap dialog
        - Game menu (ESC menu)

    Semantics:
        - Windows **open** and **close** over the current screen
        - Use open() to open the window
        - Use close() to close the window
        - Use is_open() to check if window is visible

    Implementations must define:
        - _detect(): how to detect if window is visible
        - _do_open(): how to perform the open action
        - _do_close(): how to perform the close action
    """

    def __init__(self, name: str):
        """
        Initialize window interface.

        Args:
            name: Human-readable name for logging
        """
        super().__init__(name)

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
            return self._is_visible

        # Park the cursor before detection (waits for a fresh frame only if it moved)
        CursorSafety.move_cursor_safe()

        result = self._detect()
        self._last_detection_time = now
        self._is_visible = result.found

        return self._is_visible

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

        for attempt in range(max_attempts):
            if not self._do_open():
                print(f"[{self.name}] Open action failed, attempt {attempt + 1}/{max_attempts}")
                adaptive_sleep(0.2)
                continue

            # Wait for window to appear
            if self.wait_until_open(timeout=timeout / max_attempts):
                return True

            print(f"[{self.name}] Window didn't appear, attempt {attempt + 1}/{max_attempts}")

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
            return True

        for attempt in range(max_attempts):
            if not self._do_close():
                print(f"[{self.name}] Close action failed, attempt {attempt + 1}/{max_attempts}")
                adaptive_sleep(0.2)
                continue

            # Wait for window to disappear
            if self.wait_until_closed(timeout=timeout / max_attempts):
                return True

            print(f"[{self.name}] Window didn't close, attempt {attempt + 1}/{max_attempts}")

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

    def close_with_verification(self, max_presses: int = 5) -> bool:
        """Close this window with verified ESC cascade.

        Presses ESC repeatedly, checking after each press whether the
        window is still detected. Stops when the window is gone or
        max_presses is reached.

        Returns:
            True if the window is confirmed closed
        """
        from src.common.vkeys import operational_press

        for _i in range(max_presses):
            if not self.is_open(use_cache=False):
                return True
            operational_press('esc', 1, down_time=0.5)
            adaptive_sleep(timing.get('menu_close_wait'))

        closed = not self.is_open(use_cache=False)
        if not closed:
            print(f"[{self.name}] WARNING: still open after {max_presses} ESC presses")
        return closed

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


class ScreenInterface(UIInterface):
    """
    Base class for full-screen states/screens.

    Screens are mutually exclusive full-screen UI states. Only one screen can
    be active at a time. You transition between screens rather than opening/closing them.

    Examples:
        - Login screen
        - Channel selection screen
        - Character selection screen
        - Cash Shop (full-screen mode)
        - World Map (full-screen mode)

    Semantics:
        - Screens are **states** you transition to
        - Screens are **mutually exclusive** (only one active at a time)
        - Use is_active() to check if currently on this screen
        - Use wait_for_screen() to wait for screen to appear
        - No open/close semantics (you're IN this state, not opening it)

    Implementations must define:
        - _detect(): how to detect if screen is currently active
    """

    def __init__(self, name: str):
        """
        Initialize screen interface.

        Args:
            name: Human-readable name for logging
        """
        super().__init__(name)

    def is_active(self, use_cache: bool = True) -> bool:
        """
        Check if this screen is currently active.

        Args:
            use_cache: If True, use cached result if recent enough

        Returns:
            True if screen is detected as active
        """
        now = time.time()

        # Use cached result if recent
        if use_cache and (now - self._last_detection_time) < self._detection_cache_ttl:
            return self._is_visible

        # Park the cursor before detection (waits for a fresh frame only if it moved)
        CursorSafety.move_cursor_safe()

        result = self._detect()
        self._last_detection_time = now
        self._is_visible = result.found

        return self._is_visible

    def wait_for_screen(self, timeout: float = 10.0, poll_interval: float = None) -> bool:
        """
        Wait for this screen to become active.

        Args:
            timeout: Maximum time to wait
            poll_interval: Time between detection attempts

        Returns:
            True if screen detected as active within timeout
        """
        if poll_interval is None:
            poll_interval = timing.get('frame_stabilize') * 2

        start = time.time()
        while time.time() - start < timeout:
            if self.is_active(use_cache=False):
                return True
            time.sleep(poll_interval)

        return False


def close_all_windows(windows: list, max_rounds: int = 3) -> bool:
    """Close all known open windows in cascade order.

    Checks each window for visibility and closes any that are open.
    Repeats for max_rounds to handle stacked windows where closing one
    reveals another underneath.

    Args:
        windows: List of WindowInterface instances to check
        max_rounds: Maximum cascade rounds

    Returns:
        True if all windows are confirmed closed
    """
    from src.common.vkeys import release_all_keys
    release_all_keys()

    for _ in range(max_rounds):
        any_open = False
        for window in windows:
            if window.is_open(use_cache=False):
                any_open = True
                window.close_with_verification(max_presses=3)
        if not any_open:
            return True

    return all(not w.is_open(use_cache=False) for w in windows)


__all__ = [
    'DetectionResult',
    'CursorSafety',
    'UIInterface',
    'WindowInterface',
    'ScreenInterface',
    'close_all_windows',
]
