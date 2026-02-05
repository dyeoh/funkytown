import functools
import time
from contextlib import contextmanager
from typing import Literal, Optional

from . import _utils
from ._consts import *
from ._keycodes import KEYBOARD_MAPPING
from . import exceptions
from .interception import Interception
from .strokes import KeyStroke, MouseStroke
from .types import MouseButton

# try to initialize interception, if it fails simply remember that it failed to initalize.
# I want to avoid raising the error on import and instead raise it when attempting to call
# functioality that relies on the driver, this also still allows access to non driver functionality
# such as `mouse_position()`
try:
    interception = Interception()
    INTERCEPTION_INSTALLED = True
except Exception:
    INTERCEPTION_INSTALLED = False


MOUSE_BUTTON_DELAY = 0.03
KEY_PRESS_DELAY = 0.025

# Default device IDs (will be auto-detected or loaded from env)
keyboard = 1
mouse = 11


def auto_detect_devices_quick() -> tuple[int, int]:
    """
    Quick auto-detect using HWID scan only (non-blocking).
    Used for initial startup - background detection refines later.
    
    Returns:
        Tuple of (keyboard_id, mouse_id)
    """
    if not INTERCEPTION_INSTALLED:
        return 1, 11
    
    # Quick HWID scan
    detected_keyboard = _scan_for_device(0, 10)
    detected_mouse = _scan_for_device(10, 20)
    
    return (detected_keyboard or 1, detected_mouse or 11)


def start_background_input_detection():
    """
    Start background thread to detect devices from actual user input.
    Updates global keyboard/mouse variables when real input is detected.
    """
    import threading
    
    def detect_loop():
        global keyboard, mouse
        
        if not INTERCEPTION_INSTALLED:
            return
        
        detected_keyboard = None
        detected_mouse = None
        
        # Listen continuously until both detected or timeout
        start_time = time.time()
        timeout_sec = 30  # Max 30 seconds of background monitoring
        
        while time.time() - start_time < timeout_sec:
            device = interception.wait(500)  # 500ms poll
            if device == 0:
                continue
            
            if interception.is_keyboard(device) and detected_keyboard is None:
                detected_keyboard = device
                keyboard = device
                print(f"[~] Background: keyboard={device}")
            elif interception.is_mouse(device) and detected_mouse is None:
                detected_mouse = device
                mouse = device
                print(f"[~] Background: mouse={device}")
            
            if detected_keyboard is not None and detected_mouse is not None:
                break
    
    thread = threading.Thread(target=detect_loop, daemon=True)
    thread.start()


def auto_detect_devices() -> tuple[int, int]:
    """
    Auto-detect keyboard and mouse device IDs.
    
    Priority:
    1. Detect from actual user input (monitors for real keypresses/mouse movements)
    2. Fall back to first device with valid hardware ID in each range
    3. Fall back to defaults (1, 11) if all else fails
    
    Keyboard devices are in range 0-9, mouse devices are in range 10-19.
    
    Returns:
        Tuple of (keyboard_id, mouse_id)
    """
    if not INTERCEPTION_INSTALLED:
        print("[!] Interception not installed, using defaults")
        return 1, 11
    
    print("[~] Running input-based detection (2s timeout)...")
    
    # First try to detect from actual input with short timeout
    detected_keyboard, detected_mouse = _detect_from_input(timeout_ms=2000)
    
    if detected_keyboard is not None:
        print(f"[✓] Keyboard from input: {detected_keyboard}")
    else:
        print("[~] No keyboard input detected, falling back to HWID scan...")
    
    if detected_mouse is not None:
        print(f"[✓] Mouse from input: {detected_mouse}")
    else:
        print("[~] No mouse input detected, falling back to HWID scan...")
    
    # If input detection didn't find devices, fall back to HWID scanning
    if detected_keyboard is None:
        detected_keyboard = _scan_for_device(0, 10)  # Keyboard range
        if detected_keyboard is not None:
            print(f"[~] Keyboard from HWID scan: {detected_keyboard}")
        else:
            print("[!] No keyboard found in HWID scan")
    
    if detected_mouse is None:
        detected_mouse = _scan_for_device(10, 20)  # Mouse range
        if detected_mouse is not None:
            print(f"[~] Mouse from HWID scan: {detected_mouse}")
        else:
            print("[!] No mouse found in HWID scan")
    
    # Final fallback to defaults
    keyboard_id = detected_keyboard if detected_keyboard is not None else 1
    mouse_id = detected_mouse if detected_mouse is not None else 11
    
    return keyboard_id, mouse_id


def _detect_from_input(timeout_ms: int = 2000) -> tuple[Optional[int], Optional[int]]:
    """
    Detect devices by monitoring actual user input.
    
    Listens for keyboard and mouse input events to identify which devices
    the user is actively using.
    
    Args:
        timeout_ms: Maximum time to wait for input in milliseconds
    
    Returns:
        Tuple of (keyboard_id or None, mouse_id or None)
    """
    if not INTERCEPTION_INSTALLED:
        print("[!] _detect_from_input: Interception not installed")
        return None, None
    
    detected_keyboard = None
    detected_mouse = None
    
    start_time = time.time()
    timeout_sec = timeout_ms / 1000
    
    print(f"[~] Listening for input events ({timeout_sec}s)...")
    
    while time.time() - start_time < timeout_sec:
        # Short wait to check for input
        device = interception.wait(100)  # 100ms poll
        if device == 0:
            continue  # Timeout, keep waiting
        
        # Check if it's a keyboard or mouse
        if interception.is_keyboard(device) and detected_keyboard is None:
            detected_keyboard = device
            print(f"[~] Input event: keyboard device {device}")
        elif interception.is_mouse(device) and detected_mouse is None:
            detected_mouse = device
            print(f"[~] Input event: mouse device {device}")
        
        # Stop if both detected
        if detected_keyboard is not None and detected_mouse is not None:
            print("[~] Both devices detected from input")
            break
    
    elapsed = time.time() - start_time
    print(f"[~] Input detection finished ({elapsed:.1f}s)")
    
    return detected_keyboard, detected_mouse


def _scan_for_device(start: int, end: int) -> Optional[int]:
    """
    Scan for first device with valid hardware ID in given range.
    
    Args:
        start: Start of device ID range (inclusive)
        end: End of device ID range (exclusive)
    
    Returns:
        Device ID if found, None otherwise
    """
    if not INTERCEPTION_INSTALLED:
        return None
    
    for device_id in range(start, end):
        hwid = interception.get_HWID(device_id)
        if hwid:
            return device_id
    
    return None


def initialize_devices():
    """
    Initialize keyboard and mouse device IDs.
    
    Priority:
    1. Manual mode: Use saved values from .settings/device_config.json
    2. Auto mode: Quick HWID scan, then background input detection refines
    """
    global keyboard, mouse
    import os
    import json
    
    config_file = '.settings/device_config.json'
    
    # Check config file for manual mode only
    if os.path.exists(config_file):
        try:
            with open(config_file, 'r') as f:
                config = json.load(f)
            
            mode = config.get('mode', 'auto')
            saved_keyboard = config.get('keyboard_id')
            saved_mouse = config.get('mouse_id')
            
            # If manual mode with saved values, use them directly (skip auto-detection)
            if mode == 'manual' and saved_keyboard is not None and saved_mouse is not None:
                keyboard = int(saved_keyboard)
                mouse = int(saved_mouse)
                print(f"[~] Manual mode: keyboard={keyboard}, mouse={mouse}")
                return
                
        except Exception as e:
            print(f"[!] Config load error: {e}")
    
    # Auto mode: quick HWID scan for initial values (non-blocking)
    keyboard, mouse = auto_detect_devices_quick()
    
    # Start background thread to detect from actual input (discrete, non-blocking)
    start_background_input_detection()


# Initialize devices on module load
initialize_devices()


def requires_driver(func):
    @functools.wraps(func)
    def wrapper(*args, **kwargs):
        if not INTERCEPTION_INSTALLED:
            raise exceptions.InterceptionNotInstalled
        return func(*args, **kwargs)

    return wrapper


@requires_driver
def move_to(x: int | tuple[int, int], y: Optional[int] = None) -> None:
    """Moves to a given position."""
    x, y = _utils.normalize(x, y)
    x, y = _utils.to_interception_coordinate(x, y)
    
    stroke = MouseStroke(0, MouseFlag.MOUSE_MOVE_ABSOLUTE, 0, x, y, 0)
    interception.send(mouse, stroke)


@requires_driver
def move_relative(x: int | tuple[int, int], y: Optional[int] = None) -> None:
    """Moves the cursor by a given x and y amount."""
    x, y = _utils.normalize(x, y)
    
    stroke = MouseStroke(0, MouseFlag.MOUSE_MOVE_RELATIVE, 0, x, y, 0)
    interception.send(mouse, stroke)


def mouse_position() -> tuple[int, int]:
    """Returns the position of the cursor on the monitor."""
    return _utils.get_cursor_pos()


# ============================================================================
# Smooth Movement Functions (Human-like cursor movement)
# ============================================================================

@requires_driver
def smooth_move_to(
    x: int | tuple[int, int],
    y: Optional[int] = None,
    duration: Optional[float] = None,
    speed: str = 'normal'
) -> None:
    """
    Move cursor smoothly to target position with human-like movement.
    
    Uses Bézier curves and easing for natural-looking cursor movement.
    Duration is randomized within a range based on distance if not specified.
    
    Parameters
    ----------
    x : int | tuple[int, int]
        Target X coordinate, or (x, y) tuple
    y : Optional[int]
        Target Y coordinate (if x is not a tuple)
    duration : Optional[float]
        Movement duration in seconds (0.15-0.8 if None, based on distance)
    speed : str
        'fast' (0.08-0.25s), 'normal' (0.15-0.8s), or 'slow' (0.4-1.0s)
    
    Example
    -------
    >>> smooth_move_to(500, 300)  # Normal speed
    >>> smooth_move_to((500, 300), speed='fast')  # Quick movement
    """
    from src.common.smooth_cursor import (
        smooth_move_to as _smooth_move,
        DEFAULT_CONFIG, FAST_CONFIG, PRECISE_CONFIG
    )
    
    x, y = _utils.normalize(x, y)
    
    config_map = {
        'fast': FAST_CONFIG,
        'normal': DEFAULT_CONFIG,
        'slow': PRECISE_CONFIG
    }
    config = config_map.get(speed, DEFAULT_CONFIG)
    
    _smooth_move(x, y, config=config, duration=duration, move_func=move_to)


@requires_driver
def smooth_click(
    x: int | tuple[int, int],
    y: Optional[int] = None,
    button: MouseButton = "left",
    duration: Optional[float] = None,
    speed: str = 'fast'
) -> None:
    """
    Move smoothly to position then click.
    
    Combines smooth movement with a click for natural UI interaction.
    Uses faster default speed than smooth_move_to.
    
    Parameters
    ----------
    x : int | tuple[int, int]
        Target X coordinate, or (x, y) tuple
    y : Optional[int]
        Target Y coordinate (if x is not a tuple)
    button : MouseButton
        Button to click ('left', 'right', 'middle')
    duration : Optional[float]
        Movement duration in seconds
    speed : str
        'fast', 'normal', or 'slow'
    """
    from src.common.smooth_cursor import (
        DEFAULT_CONFIG, FAST_CONFIG, PRECISE_CONFIG
    )
    
    x, y = _utils.normalize(x, y)
    
    config_map = {
        'fast': FAST_CONFIG,
        'normal': DEFAULT_CONFIG,
        'slow': PRECISE_CONFIG
    }
    config = config_map.get(speed, FAST_CONFIG)
    
    # Import the smooth click function
    from src.common.smooth_cursor import smooth_click as _smooth_click
    
    # Use our move_to and click functions
    def do_click():
        if button == "left":
            left_click(1)
        elif button == "right":
            right_click(1)
        else:
            mouse_down(button)
            mouse_up(button)
    
    # Move smoothly then click
    from src.common.smooth_cursor import smooth_move_to as _smooth_move
    _smooth_move(x, y, config=config, duration=duration, move_func=move_to)
    time.sleep(0.02)
    do_click()


@requires_driver
def click(
    x: Optional[int | tuple[int, int]] = None,
    y: Optional[int] = None,
    button: MouseButton = "left",
    clicks: int = 1,
    interval: int | float = 0.1,
    delay: int | float = 0.3,
) -> None:
    """Clicks at a given position.

    Parameters
    ----------
    button :class:`Literal["left", "right", "middle", "mouse4", "mouse5"]`:
        The button to click once moved to the location (if passed), default "left".

    clicks :class:`int`:
        The amount of mouse clicks to perform with the given button

    interval :class:`int | float`:
        The interval between multiple clicks, only applies if clicks > 1

    delay :class:`int | float`:
        The delay between moving and clicking.
    """
    if x is not None:
        move_to(x, y)

    time.sleep(delay)

    for _ in range(clicks):
        mouse_down(button)
        mouse_up(button)

        if clicks > 1:
            time.sleep(interval)


@requires_driver
def left_click(clicks: int = 1, interval: int | float = 0.1) -> None:
    """Left clicks at the current position."""
    click(button="left", clicks=clicks, interval=interval)


@requires_driver
def right_click(clicks: int = 1, interval: int | float = 0.1) -> None:
    """Right cicks at the current position."""
    click(button="right", clicks=clicks, interval=interval)


@requires_driver
def press(key: str, presses: int = 1, interval: int | float = 0.1) -> None:
    """Presses a key.

    Parameters
    ----------
    key :class:`str`:
        The key to press.

    presses :class:`int`:
        The amount of presses to perform with the given key.

    interval :class:`int | float`:
        The interval between multiple presses, only applies if presses > 1.
    """
    for _ in range(presses):
        try:
            key_down(key)
            key_up(key)
        except KeyError:
            raise exceptions.InvalidKeyRequested(key)
        if presses > 1:
            time.sleep(interval)


@requires_driver
def write(term: str, interval: int | float = 0.05) -> None:
    """Writes a term by sending each key one after another.

    Parameters
    ----------
    term :class:`str`:
        The term to write.

    interval :class:`int | float`:
        The interval between pressing of the different characters.
    """
    for c in term.lower():
        press(c)
        time.sleep(interval)


@requires_driver
def scroll(direction: Literal["up", "down"]) -> None:
    """Scrolls the mouse wheel one unit in a given direction."""
    amount = (
        MouseRolling.MOUSE_WHEEL_UP
        if direction == "up"
        else MouseRolling.MOUSE_WHEEL_DOWN
    )

    stroke = MouseStroke(MouseState.MOUSE_WHEEL, 0, amount, 0, 0, 0)
    interception.send(mouse, stroke)
    time.sleep(0.025)

@requires_driver
def key_down(key: str, delay: Optional[float] = None, keyState = KeyState.KEY_DOWN ) -> None:
    """Holds a key down, will not be released automatically.

    If you want to hold a key while performing an action, please use
    `hold_key`, which offers a context manager.
    """
    stroke = KeyStroke(KEYBOARD_MAPPING[key], keyState, 0)
    interception.send(keyboard, stroke)


@requires_driver
def key_up(key: str, delay: Optional[float] = None, keyState = KeyState.KEY_UP) -> None:
    """Releases a key."""
    stroke = KeyStroke(KEYBOARD_MAPPING[key], keyState, 0)
    interception.send(keyboard, stroke)


@requires_driver
def mouse_down(button: MouseButton, delay: Optional[float] = None) -> None:
    """Holds a mouse button down, will not be released automatically.

    If you want to hold a mouse button while performing an action, please use
    `hold_mouse`, which offers a context manager.
    """
    down, _ = MouseState.from_string(button)

    stroke = MouseStroke(down, MouseFlag.MOUSE_MOVE_ABSOLUTE, 0, 0, 0, 0)
    interception.send(mouse, stroke)
    time.sleep(delay or MOUSE_BUTTON_DELAY)


@requires_driver
def mouse_up(button: MouseButton, delay: Optional[float] = None) -> None:
    """Releases a mouse button."""
    _, up = MouseState.from_string(button)

    stroke = MouseStroke(up, MouseFlag.MOUSE_MOVE_ABSOLUTE, 0, 0, 0, 0)
    interception.send(mouse, stroke)
    time.sleep(delay or MOUSE_BUTTON_DELAY)


@requires_driver
@contextmanager
def hold_mouse(button: MouseButton):
    """A context manager to hold a mouse button while performing another action.

    Example:
    ```py
    with interception.hold_mouse("left"):
        interception.move_to(300, 300)
    """
    mouse_down(button=button)
    try:
        yield
    finally:
        mouse_up(button=button)


@requires_driver
@contextmanager
def hold_key(key: str):
    """A context manager to hold a mouse button while performing another action.

    Example:
    ```py
    with interception.hold_key("ctrl"):
        interception.press("c")
    """
    key_down(key)
    try:
        yield
    finally:
        key_up(key)


@requires_driver
def capture_keyboard() -> int:
    """Captures keyboard keypresses until the `Escape` key is pressed.

    Filters out non `KEY_DOWN` events to not post the same capture twice.
    """
    context = Interception()
    context.set_filter(context.is_keyboard, FilterKeyState.FILTER_KEY_DOWN)

    print("Capturing keyboard presses, press ESC to quit.")
    try:
        while True:
            device = context.wait()
            stroke = context.receive(device)

            if stroke.code == 0x01:
                print("ESC pressed, exited.")
                return device

            print(f"Received stroke {stroke} on keyboard device {device}")
            context.send(device, stroke)
    finally:
        context._destroy_context()


@requires_driver
def capture_mouse() -> int:
    """Captures mouse left clicks until the `Escape` key is pressed.

    Filters out non `LEFT_BUTTON_DOWN` events to not post the same capture twice.
    """
    context = Interception()
    context.set_filter(context.is_mouse, FilterMouseState.FILTER_MOUSE_LEFT_BUTTON_DOWN)
    context.set_filter(context.is_keyboard, FilterKeyState.FILTER_KEY_DOWN)

    print("Capturing mouse left clicks, press ESC to quit.")
    try:
        while True:
            device = context.wait()
            stroke = context.receive(device)

            if context.is_keyboard(device) and stroke.code == 0x01:
                print("ESC pressed, exited.")
                return device

            elif not context.is_keyboard(device):
                print(f"Received stroke {stroke} on mouse device {device}")

            context.send(device, stroke)
    finally:
        context._destroy_context()


@requires_driver
def listen_to_keyboard() -> int:
    """Captures keyboard keypresses until the `Escape` key is pressed.

    Doesn't filter out any events at all.
    """
    context = Interception()
    context.set_filter(context.is_keyboard, FilterKeyState.FILTER_KEY_ALL)

    print("Press any key on your keyboard")
    try:
        while True:
            device = context.wait()
            stroke = context.receive(device)

            if stroke.code:
                return device

            print(f"Received stroke {stroke} on keyboard device {device}")
            context.send(device, stroke)
    finally:
        context._destroy_context()


@requires_driver
def listen_to_mouse() -> int:
    """Captures mouse movements / clicks until the `Escape` key is pressed.

    Doesn't filter out any events at all.
    """
    context = Interception()
    context.set_filter(context.is_mouse, FilterMouseState.FILTER_MOUSE_ALL)
    context.set_filter(context.is_keyboard, FilterKeyState.FILTER_KEY_DOWN)

    print("Move your mouse")
    try:
        while True:
            device = context.wait()
            stroke = context.receive(device)

            if context.is_keyboard(device) and stroke.code == 0x01:
                print("ESC pressed, exited.")
                # return device

            elif not context.is_keyboard(device):
                print(f"Received stroke {stroke} on mouse device {device}")
                return device

            context.send(device, stroke)
    finally:
        context._destroy_context()
