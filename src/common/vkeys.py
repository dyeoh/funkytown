"""A module for simulating low-level keyboard and mouse key presses."""

import ctypes
import time
import interception
from src.common import utils
from src.common.timing import timing, adaptive_sleep, wait_with_timeout, verify_with_retry
from random import random
from dotenv import load_dotenv
from src.common import key_state

load_dotenv()

# ---------------------------------------------------------------------------
# Win32 mouse fallback for Hyper-V VMs
# ---------------------------------------------------------------------------
# Interception mouse absolute positioning doesn't work on Hyper-V synthetic
# mouse devices (TS_INPT\TS_MOU). Detect this at import time by querying
# the Interception driver for device HWIDs. If any mouse device is synthetic,
# use SetCursorPos + mouse_event as fallback.
# Keyboard input via Interception continues to work fine.

MOUSEEVENTF_MOVE = 0x0001
MOUSEEVENTF_LEFTDOWN = 0x0002
MOUSEEVENTF_LEFTUP = 0x0004
MOUSEEVENTF_RIGHTDOWN = 0x0008
MOUSEEVENTF_RIGHTUP = 0x0010
MOUSEEVENTF_ABSOLUTE = 0x8000

_user32 = ctypes.windll.user32

# Screen metrics for absolute coordinate conversion
_SM_CXSCREEN = 0
_SM_CYSCREEN = 1


def _detect_win32_mouse() -> bool:
    """Check if we should use win32 mouse instead of Interception.

    Queries the Interception driver directly for mouse device HWIDs.
    Returns True on Hyper-V VMs where the synthetic mouse device
    doesn't support Interception absolute positioning.
    """
    try:
        from interception.interception import Interception as _IC

        # Create a fresh context to query HWIDs
        ctx = _IC()
        try:
            mouse_id = interception.inputs.mouse
            hwid = ctx.get_HWID(mouse_id)
            print(f'[vkeys] Mouse device {mouse_id} HWID: {repr(hwid)}')

            if hwid and 'TS_INPT' in hwid:
                print(f'[vkeys] Hyper-V synthetic mouse detected — using win32 fallback')
                return True

            # Also scan all mouse devices (10-19) in case the cached ID is wrong
            for dev_id in range(10, 20):
                if dev_id == mouse_id:
                    continue
                dev_hwid = ctx.get_HWID(dev_id)
                if dev_hwid:
                    print(f'[vkeys] Mouse device {dev_id} HWID: {repr(dev_hwid)}')
                    if 'TS_INPT' in dev_hwid:
                        print(f'[vkeys] Hyper-V synthetic mouse found at device {dev_id} — using win32 fallback')
                        return True
        finally:
            ctx._destroy_context()
    except Exception as e:
        print(f'[vkeys] HWID detection failed: {e}')
    return False


USE_WIN32_MOUSE = _detect_win32_mouse()
print(f'[vkeys] USE_WIN32_MOUSE = {USE_WIN32_MOUSE}')


def _to_absolute(x: int, y: int) -> tuple:
    """Convert screen coordinates to 0-65535 absolute range for mouse_event."""
    screen_w = _user32.GetSystemMetrics(_SM_CXSCREEN)
    screen_h = _user32.GetSystemMetrics(_SM_CYSCREEN)
    if screen_w <= 0 or screen_h <= 0:
        screen_w, screen_h = 1920, 1080
    return (
        int(x * 65536 / screen_w),
        int(y * 65536 / screen_h),
    )


def _win32_move_to(x: int, y: int):
    """Move cursor using SetCursorPos + absolute mouse_event for reliability.

    On Hyper-V VMs, SetCursorPos alone may not take effect before a
    subsequent mouse_event fires. Sending an additional MOVE|ABSOLUTE
    event ensures the cursor is at the target position through the
    same input pipeline used by clicks.
    """
    x, y = int(x), int(y)
    _user32.SetCursorPos(x, y)
    abs_x, abs_y = _to_absolute(x, y)
    _user32.mouse_event(
        MOUSEEVENTF_MOVE | MOUSEEVENTF_ABSOLUTE, abs_x, abs_y, 0, 0
    )


def _win32_left_click(count: int = 1):
    """Left click using win32 mouse_event."""
    for _ in range(count):
        _user32.mouse_event(MOUSEEVENTF_LEFTDOWN, 0, 0, 0, 0)
        time.sleep(0.05)
        _user32.mouse_event(MOUSEEVENTF_LEFTUP, 0, 0, 0, 0)
        if count > 1:
            time.sleep(0.08)


def _win32_right_click(count: int = 1):
    """Right click using win32 mouse_event."""
    for _ in range(count):
        _user32.mouse_event(MOUSEEVENTF_RIGHTDOWN, 0, 0, 0, 0)
        time.sleep(0.05)
        _user32.mouse_event(MOUSEEVENTF_RIGHTUP, 0, 0, 0, 0)
        if count > 1:
            time.sleep(0.08)


def mouse_move_to(x, y):
    """Move cursor to (x, y) using the appropriate backend."""
    if USE_WIN32_MOUSE:
        _win32_move_to(x, y)
    else:
        interception.move_to(x, y)


def mouse_left_click(count=1):
    """Left click using the appropriate backend."""
    if USE_WIN32_MOUSE:
        _win32_left_click(count)
    else:
        interception.left_click(count)


def mouse_right_click(count=1):
    """Right click using the appropriate backend."""
    if USE_WIN32_MOUSE:
        _win32_right_click(count)
    else:
        interception.right_click(count)


# https://docs.microsoft.com/en-us/windows/win32/inputdev/virtual-key-codes?redirectedfrom=MSDN
KEY_MAP = {
    'left': 0x25,   # Arrow keys
    'up': 0x26,
    'right': 0x27,
    'down': 0x28,

    'backspace': 0x08,      # Special keys
    'tab': 0x09,
    'enter': 0x0D,
    'shift': 0x10,
    'ctrl': 0x11,
    'alt': 0x12,
    'caps lock': 0x14,
    'esc': 0x1B,
    'space': 0x20,
    'page up': 0x21,
    'page down': 0x22,
    'end': 0x23,
    'home': 0x24,
    'insert': 0x2D,
    'delete': 0x2E,

    '0': 0x30,      # Numbers
    '1': 0x31,
    '2': 0x32,
    '3': 0x33,
    '4': 0x34,
    '5': 0x35,
    '6': 0x36,
    '7': 0x37,
    '8': 0x38,
    '9': 0x39,

    'a': 0x41,      # Letters
    'b': 0x42,
    'c': 0x43,
    'd': 0x44,
    'e': 0x45,
    'f': 0x46,
    'g': 0x47,
    'h': 0x48,
    'i': 0x49,
    'j': 0x4A,
    'k': 0x4B,
    'l': 0x4C,
    'm': 0x4D,
    'n': 0x4E,
    'o': 0x4F,
    'p': 0x50,
    'q': 0x51,
    'r': 0x52,
    's': 0x53,
    't': 0x54,
    'u': 0x55,
    'v': 0x56,
    'w': 0x57,
    'x': 0x58,
    'y': 0x59,
    'z': 0x5A,

    'f1': 0x70,     # Functional keys
    'f2': 0x71,
    'f3': 0x72,
    'f4': 0x73,
    'f5': 0x74,
    'f6': 0x75,
    'f7': 0x76,
    'f8': 0x77,
    'f9': 0x78,
    'f10': 0x79,
    'f11': 0x7A,
    'f12': 0x7B,
    'num lock': 0x90,
    'scroll lock': 0x91,

    ';': 0xBA,      # Special characters
    '=': 0xBB,
    ',': 0xBC,
    '-': 0xBD,
    '.': 0xBE,
    '/': 0xBF,
    '`': 0xC0,
    '[': 0xDB,
    '\\': 0xDC,
    ']': 0xDD,
    "'": 0xDE
}

directions = {'left', 'down', 'up', 'right'}


#################################
#           Functions           #
#################################
def key_down(key):
    """
    Simulates a key-down action. Can be cancelled by Bot.toggle_enabled.
    :param key:     The key to press.
    :return:        None
    """

    key = key.lower()
    if key not in KEY_MAP.keys():
        print(f"Invalid keyboard input: '{key}'.")
    else:
        if key in directions:
            interception.key_down(key, None, 2)
        else:
            interception.key_down(key)



def key_up(key):
    """
    Simulates a key-up action. Cannot be cancelled by Bot.toggle_enabled.
    This is to ensure no keys are left in the 'down' state when the program pauses.
    :param key:     The key to press.
    :return:        None
    """

    key = key.lower()
    if key not in KEY_MAP.keys():
        print(f"Invalid keyboard input: '{key}'.")
    else:
        if key in directions:
            interception.key_up(key, None, 3)
        else:
            interception.key_up(key)



# Jitter parameters for humanized key timing
_ROUTINE_JITTER_BASE = 0.85
_ROUTINE_JITTER_RANGE = 0.3
_OPERATIONAL_JITTER_BASE = 0.8
_OPERATIONAL_JITTER_RANGE = 0.4
_OPERATIONAL_TIMING_MULTIPLIER = 1.2


def _press_core(key, n, down_time, up_time, jitter_base, jitter_range):
    """Core press loop shared by press() and operational_press()."""
    for _ in range(n):
        key_down(key)
        time.sleep(down_time * (jitter_base + jitter_range * random()))
        key_up(key)
        time.sleep(up_time * (jitter_base + jitter_range * random()))


@utils.run_if_enabled
def press(key, n, down_time=None, up_time=None):
    """
    Presses KEY N times, holding it for DOWN_TIME seconds, and releasing for UP_TIME seconds.
    Uses adaptive timing if down_time/up_time not specified.

    :param key:         The keyboard input to press.
    :param n:           Number of times to press KEY.
    :param down_time:   Duration of down-press (in seconds). Uses adaptive timing if None.
    :param up_time:     Duration of release (in seconds). Uses adaptive timing if None.
    :return:            None
    """
    is_direction = key.lower() in directions if isinstance(key, str) else False
    adaptive_down, adaptive_up = timing.get_key_timing(is_direction)

    actual_down = down_time if down_time is not None else adaptive_down
    actual_up = up_time if up_time is not None else adaptive_up

    _press_core(key, n, actual_down, actual_up, _ROUTINE_JITTER_BASE, _ROUTINE_JITTER_RANGE)


@utils.run_if_enabled
def click(position, button='left', verify_move=True):
    """
    Simulate a mouse click with BUTTON at POSITION.
    Uses adaptive timing for more reliable clicks on all systems.

    :param position:    The (x, y) position at which to click.
    :param button:      Either the left or right mouse button.
    :param verify_move: Whether to add a small delay after move to ensure cursor is positioned.
    :return:            None
    """
    if button not in ['left', 'right']:
        print(f"'{button}' is not a valid mouse button.")
    else:
        mouse_move_to(position[0], position[1])
        if verify_move:
            time.sleep(timing.get('input_registration'))
        if button == 'left':
            mouse_left_click(1)
        else:
            mouse_right_click(1)


def select_all():
    """
    Simulate Ctrl+A (select all) using separate key_down/key_up calls.
    The interception driver does not accept combo strings like 'ctrl+a'.
    """
    key_down('ctrl')
    try:
        time.sleep(0.03)
        key_down('a')
        time.sleep(0.05)
        key_up('a')
        time.sleep(0.03)
    finally:
        key_up('ctrl')
    time.sleep(0.05)


def operational_press(key, n=1, down_time=None, up_time=None):
    """
    Presses KEY N times, holding it for DOWN_TIME seconds, and releasing for UP_TIME seconds.
    Only works when Auto Maple is disabled. Uses adaptive timing if times not specified.

    :param key:         The keyboard input to press.
    :param n:           Number of times to press KEY.
    :param down_time:   Duration of down-press (in seconds). Uses adaptive timing if None.
    :param up_time:     Duration of release (in seconds). Uses adaptive timing if None.
    :return:            None
    """
    is_direction = key.lower() in directions if isinstance(key, str) else False
    adaptive_down, adaptive_up = timing.get_key_timing(is_direction)

    # Use slightly longer defaults for operational (non-routine) presses
    actual_down = down_time if down_time is not None else (adaptive_down * _OPERATIONAL_TIMING_MULTIPLIER)
    actual_up = up_time if up_time is not None else (adaptive_up * _OPERATIONAL_TIMING_MULTIPLIER)

    _press_core(key, n, actual_down, actual_up, _OPERATIONAL_JITTER_BASE, _OPERATIONAL_JITTER_RANGE)


def operational_click(position, button='left', pre_delay=None, post_delay=None, clicks=1):
    """
    Simulate a mouse click with BUTTON at POSITION.
    Only works when Auto Maple is disabled. Uses adaptive timing for reliable UI clicks.

    :param position:    The (x, y) position at which to click.
    :param button:      Either the left or right mouse button.
    :param pre_delay:   Delay before clicking after moving cursor. Uses adaptive timing if None.
    :param post_delay:  Delay after clicking. Uses adaptive timing if None.
    :param clicks:      Number of clicks to perform (e.g. 2 for double-click).
    :return:            None
    """
    if button not in ['left', 'right']:
        print(f"'{button}' is not a valid mouse button.")
    else:
        adaptive_pre, adaptive_post = timing.get_click_timing(is_menu=True)

        actual_pre = pre_delay if pre_delay is not None else adaptive_pre
        actual_post = post_delay if post_delay is not None else adaptive_post

        mouse_move_to(position[0], position[1])
        time.sleep(actual_pre)
        for i in range(clicks):
            if button == 'left':
                mouse_left_click(1)
            else:
                mouse_right_click(1)
            if i < clicks - 1:
                time.sleep(0.05)
        time.sleep(actual_post)


def smooth_click(position, button='left', speed='fast', duration=None):
    """
    Simulate a smooth, human-like mouse movement and click at POSITION.
    Uses Bézier curves and easing for natural-looking cursor movement.
    Only works when Auto Maple is disabled.

    :param position:    The (x, y) position at which to click.
    :param button:      Either the left or right mouse button.
    :param speed:       'fast' (0.08-0.25s), 'normal' (0.15-0.8s), or 'slow' (0.4-1.0s)
    :param duration:    Explicit duration in seconds (overrides speed preset if set)
    :return:            None
    """
    if button not in ['left', 'right']:
        print(f"'{button}' is not a valid mouse button.")
        return

    from src.common.smooth_cursor import (
        smooth_move_to,
        FAST_CONFIG, DEFAULT_CONFIG, PRECISE_CONFIG
    )

    config_map = {
        'fast': FAST_CONFIG,
        'normal': DEFAULT_CONFIG,
        'slow': PRECISE_CONFIG
    }
    config = config_map.get(speed, FAST_CONFIG)

    # Smooth move to position
    smooth_move_to(position[0], position[1], config=config, duration=duration)

    # Small delay before click (human reaction time)
    time.sleep(timing.get('input_registration'))

    # Perform click
    if button == 'left':
        mouse_left_click(1)
    else:
        mouse_right_click(1)


@utils.run_if_enabled
def smooth_click_enabled(position, button='left', speed='normal', duration=None):
    """
    Same as smooth_click but only works when bot is enabled.
    Uses human-like cursor movement with Bézier curves.

    :param position:    The (x, y) position at which to click.
    :param button:      Either the left or right mouse button.
    :param speed:       'fast', 'normal', or 'slow'
    :param duration:    Explicit duration in seconds
    :return:            None
    """
    smooth_click(position, button, speed, duration)


# =====================================================================
# Mobbing key management — tracks keys held for continuous attacks
# (e.g., Len's Plum Blossom, WH's WAB). Auto-released before Buff,
# Move/Adjust, and Rune solving, then restored after.
# =====================================================================
_active_mobbing_keys = set()   # Keys the user intends to hold for mobbing
_suppress_count = 0            # Nesting counter for release/restore pairs


def hold_mobbing_key(key):
    """Start holding a mobbing key (user intent — e.g., KeyDownPB)."""
    key_down(key)
    _active_mobbing_keys.add(key)


def release_mobbing_key(key):
    """Stop holding a mobbing key (user intent — e.g., KeyUpPB)."""
    key_up(key)
    _active_mobbing_keys.discard(key)


def release_all_mobbing_keys():
    """Temporarily release all held mobbing keys (system action).

    Nesting-safe: only physically releases on the outermost call.
    Call restore_all_mobbing_keys() when the interrupting action completes.

    Returns:
        True if keys were physically released, False otherwise.
    """
    global _suppress_count
    released = False
    if _suppress_count == 0 and _active_mobbing_keys:
        for key in _active_mobbing_keys:
            key_up(key)
        released = True
    _suppress_count += 1
    return released


def restore_all_mobbing_keys():
    """Re-press all mobbing keys after a temporary release.

    Nesting-safe: only physically restores on the outermost call.
    """
    global _suppress_count
    _suppress_count = max(0, _suppress_count - 1)
    if _suppress_count == 0 and _active_mobbing_keys:
        for key in _active_mobbing_keys:
            key_down(key)


def clear_mobbing_keys():
    """Reset mobbing key state (e.g., on command book reload or bot stop)."""
    global _suppress_count
    for key in _active_mobbing_keys:
        key_up(key)
    _active_mobbing_keys.clear()
    _suppress_count = 0


def check_held_keys():
    """Check what keys are currently held down."""
    held_keys = []
    common_keys = ['w', 'a', 's', 'd', 'up', 'down', 'left', 'right',
                #   'shift', 'ctrl', 'alt', 'space', 'enter', 'tab',
                  'q', 'e', 'r', 't', 'y', 'u', 'i', 'o', 'p',
                  'f', 'g', 'h', 'j', 'k', 'l', 'z', 'x', 'c', 'v', 'b', 'n', 'm',
                  '1', '2', '3', '4', '5', '6', '7', '8', '9', '0']

    for key in common_keys:
        if key_state.is_pressed(key):
            held_keys.append(key)

    return held_keys

def release_all_keys():
    """Release all keys that are currently held down."""
    held_keys = check_held_keys()
    print(f"Keys currently held: {held_keys}")

    for key in held_keys:
        try:
            key_up(key)
            print(f"Released key: {key}")
        except (ValueError, OSError) as e:
            print(f"Failed to release key '{key}': {e}")
