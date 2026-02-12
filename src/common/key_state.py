"""Low-level key state queries using Win32 GetAsyncKeyState.

Replaces the `keyboard` library for is_pressed() and read_key() without
installing any system-wide WH_KEYBOARD_LL hooks. This eliminates the buggy
atexit handler in the `keyboard` library that could block keyboard input
system-wide after process exit.

Functions:
    is_pressed: Check if a key is currently held down.
    read_key: Block until any key is pressed and return its name.
"""

import ctypes
import time

user32 = ctypes.windll.user32

# Map readable key names to Windows virtual key codes.
# Mirrors the KEY_MAP in vkeys.py for consistency.
_VK_MAP = {
    'left': 0x25,   'up': 0x26,   'right': 0x27,   'down': 0x28,
    'backspace': 0x08, 'tab': 0x09, 'enter': 0x0D, 'shift': 0x10,
    'ctrl': 0x11, 'alt': 0x12, 'caps lock': 0x14, 'esc': 0x1B,
    'space': 0x20, 'page up': 0x21, 'page down': 0x22,
    'end': 0x23, 'home': 0x24, 'insert': 0x2D, 'delete': 0x2E,
    '0': 0x30, '1': 0x31, '2': 0x32, '3': 0x33, '4': 0x34,
    '5': 0x35, '6': 0x36, '7': 0x37, '8': 0x38, '9': 0x39,
    'a': 0x41, 'b': 0x42, 'c': 0x43, 'd': 0x44, 'e': 0x45,
    'f': 0x46, 'g': 0x47, 'h': 0x48, 'i': 0x49, 'j': 0x4A,
    'k': 0x4B, 'l': 0x4C, 'm': 0x4D, 'n': 0x4E, 'o': 0x4F,
    'p': 0x50, 'q': 0x51, 'r': 0x52, 's': 0x53, 't': 0x54,
    'u': 0x55, 'v': 0x56, 'w': 0x57, 'x': 0x58, 'y': 0x59, 'z': 0x5A,
    'f1': 0x70, 'f2': 0x71, 'f3': 0x72, 'f4': 0x73, 'f5': 0x74,
    'f6': 0x75, 'f7': 0x76, 'f8': 0x77, 'f9': 0x78, 'f10': 0x79,
    'f11': 0x7A, 'f12': 0x7B,
    'num lock': 0x90, 'scroll lock': 0x91,
    ';': 0xBA, '=': 0xBB, ',': 0xBC, '-': 0xBD, '.': 0xBE,
    '/': 0xBF, '`': 0xC0, '[': 0xDB, '\\': 0xDC, ']': 0xDD, "'": 0xDE,
}

# Reverse map: VK code → key name (for read_key)
_VK_TO_NAME = {vk: name for name, vk in _VK_MAP.items()}


def is_pressed(key):
    """Check if a key is currently held down.
    
    Uses GetAsyncKeyState which queries physical key state without hooks.
    The high bit (0x8000) indicates the key is currently down.
    
    Args:
        key: Key name string (e.g., 'f10', 'enter', 'a').
    
    Returns:
        True if the key is currently pressed, False otherwise.
    """
    key = key.lower()
    vk = _VK_MAP.get(key)
    if vk is None:
        return False
    return bool(user32.GetAsyncKeyState(vk) & 0x8000)


def read_key():
    """Block until a key is pressed and return its name.
    
    Polls all mapped keys at ~5ms intervals. Returns the name of the
    first key detected as pressed. Used by GUI keybinding capture.
    
    Returns:
        The name string of the pressed key (e.g., 'f10', 'a').
    """
    while True:
        for vk, name in _VK_TO_NAME.items():
            if user32.GetAsyncKeyState(vk) & 0x8000:
                # Wait for release to avoid repeats
                while user32.GetAsyncKeyState(vk) & 0x8000:
                    time.sleep(0.01)
                return name
        time.sleep(0.005)
