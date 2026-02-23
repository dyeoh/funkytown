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
needs_recalibration = False


def auto_detect_devices_quick() -> tuple[int, int]:
    """
    Quick auto-detect using HWID scan only (non-blocking).
    Used for initial startup.
    
    Returns:
        Tuple of (keyboard_id, mouse_id)
    """
    if not INTERCEPTION_INSTALLED:
        return 1, 11
    
    # Quick HWID scan
    detected_keyboard = _scan_for_device(0, 10)
    detected_mouse = _scan_for_device(10, 20)
    
    return (detected_keyboard or 1, detected_mouse or 11)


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


def _safe_print(msg: str):
    """Print with fallback for consoles that can't encode Unicode (e.g. cp1252)."""
    try:
        print(msg)
    except UnicodeEncodeError:
        print(msg.encode('ascii', errors='replace').decode('ascii'))


def _normalize_hwid(hwid: Optional[str]) -> str:
    """Strip trailing null bytes and whitespace from HWID strings.

    The Interception driver returns null-terminated strings whose trailing
    \\x00 characters survive JSON round-trips inconsistently, causing
    comparison failures across restarts.
    """
    if not hwid:
        return ''
    return hwid.rstrip('\x00').strip()


def _find_device_by_hwid(hwid: str, start: int, end: int) -> Optional[int]:
    """Scan device range for a device whose HWID matches the given string."""
    if not hwid or not INTERCEPTION_INSTALLED:
        return None
    hwid = _normalize_hwid(hwid)
    for device_id in range(start, end):
        candidate = _normalize_hwid(interception.get_HWID(device_id))
        if candidate and candidate == hwid:
            return device_id
    return None


def _verify_or_rescan(saved_id: int, saved_hwid: str,
                      start: int, end: int, label: str) -> int:
    """Verify saved device ID still matches its HWID; rescan if not.

    Falls back to saved_id if no HWID was stored (backward compat)
    or if no matching device is found.
    """
    global needs_recalibration

    saved_hwid = _normalize_hwid(saved_hwid)
    if not saved_hwid:
        return saved_id

    current_hwid = _normalize_hwid(interception.get_HWID(saved_id))
    if current_hwid == saved_hwid:
        return saved_id

    _safe_print(f"[!] {label.capitalize()} HWID mismatch at device {saved_id} "
               f"(expected '{saved_hwid}', got '{current_hwid}') -- scanning...")
    found_id = _find_device_by_hwid(saved_hwid, start, end)
    if found_id is not None:
        _safe_print(f"[+] {label.capitalize()} re-mapped: device {saved_id} -> {found_id}")
        return found_id

    _safe_print(f"[!] {label.capitalize()} HWID not found in range {start}-{end-1}, "
                f"falling back to saved ID {saved_id}")
    needs_recalibration = True
    return saved_id


def _find_config_file() -> Optional[str]:
    """Locate .settings/devices.json using multiple strategies.

    Returns the first existing path, or None.
    """
    import os
    candidates = []

    # 1. CWD-based — most reliable when bot runs from project root
    candidates.append(os.path.join(os.getcwd(), '.settings', 'devices.json'))

    # 2. __file__-based — works when package lives inside the project tree
    try:
        file_root = os.path.dirname(os.path.dirname(
            os.path.dirname(os.path.dirname(os.path.abspath(__file__)))))
        candidates.append(os.path.join(file_root, '.settings', 'devices.json'))
    except Exception:
        pass

    for path in candidates:
        if os.path.exists(path):
            return path
    return None


def initialize_devices():
    """
    Initialize keyboard and mouse device IDs.

    Priority:
    1. Load saved values from devices.json (from previous calibration)
       - If frozen with HWIDs, verify IDs still match and rescan if needed
    2. HWID scan for devices (only if no saved values)
    3. Default to 1, 11
    """
    global keyboard, mouse
    import os
    import json

    config_file = _find_config_file()
    print(f"[~] Device config: {config_file or 'not found'} (cwd={os.getcwd()})")

    if config_file is None:
        print("[~] No device config found — will use HWID scan or defaults")
    else:
        try:
            with open(config_file, 'r') as f:
                cfg = json.load(f)
            saved_keyboard = cfg.get('keyboard_id')
            saved_mouse = cfg.get('mouse_id')

            if saved_keyboard is not None and saved_mouse is not None:
                keyboard = int(saved_keyboard)
                mouse = int(saved_mouse)
                is_frozen = cfg.get('frozen', False)
                label = "frozen" if is_frozen else "saved"

                # HWID verification — only when frozen and driver is available
                remapped = False
                if is_frozen and INTERCEPTION_INSTALLED:
                    old_kb, old_ms = keyboard, mouse
                    keyboard = _verify_or_rescan(
                        keyboard, cfg.get('keyboard_hwid', ''),
                        start=0, end=10, label='keyboard')
                    mouse = _verify_or_rescan(
                        mouse, cfg.get('mouse_hwid', ''),
                        start=10, end=20, label='mouse')
                    remapped = (keyboard != old_kb or mouse != old_ms)

                # Persist re-mapped IDs so next restart is clean
                if remapped:
                    try:
                        kb_hwid = _normalize_hwid(interception.get_HWID(keyboard))
                        ms_hwid = _normalize_hwid(interception.get_HWID(mouse))
                        with open(config_file, 'w') as f:
                            json.dump({
                                'keyboard_id': keyboard, 'keyboard_hwid': kb_hwid,
                                'mouse_id': mouse, 'mouse_hwid': ms_hwid,
                                'frozen': True,
                            }, f)
                    except Exception as e:
                        print(f"[!] Failed to persist remapped device IDs: {e}")

                _safe_print(f"[+] Devices ({label}): keyboard={keyboard}, mouse={mouse}")
                return
        except Exception as e:
            print(f"[!] Failed to load device config from {config_file}: {e}")

    if not INTERCEPTION_INSTALLED:
        print("[~] Interception not installed, using defaults: keyboard=1, mouse=11")
        return

    detected_keyboard = _scan_for_device(0, 10)
    detected_mouse = _scan_for_device(10, 20)

    keyboard = detected_keyboard if detected_keyboard is not None else 1
    mouse = detected_mouse if detected_mouse is not None else 11

    print(f"[~] Devices (HWID scan): keyboard={keyboard}, mouse={mouse}")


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
    code = KEYBOARD_MAPPING[key]
    if code >= 1024:
        code = (code - 1024) & 0x7F  # Strip extended marker, convert break→make code
        keyState = keyState | KeyState.KEY_E0
    stroke = KeyStroke(code, keyState, 0)
    interception.send(keyboard, stroke)


@requires_driver
def key_up(key: str, delay: Optional[float] = None, keyState = KeyState.KEY_UP) -> None:
    """Releases a key."""
    code = KEYBOARD_MAPPING[key]
    if code >= 1024:
        code = (code - 1024) & 0x7F  # Strip extended marker, convert break→make code
        keyState = keyState | KeyState.KEY_E0
    stroke = KeyStroke(code, keyState, 0)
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
