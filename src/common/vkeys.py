"""A module for simulating low-level keyboard and mouse key presses."""

import time
import interception
import os
from src.common import utils
from random import random
from dotenv import load_dotenv
import keyboard

load_dotenv()

def parse_device(env_var, fallback_func):
    """Try to get device from env; fallback to function if not valid."""
    value = os.getenv(env_var)
    if value and value.isdigit():
        return int(value)
    return fallback_func()

# Get device values from environment or fallback to listener
kdevice = parse_device("KDEVICE", interception.listen_to_keyboard)
mdevice = parse_device("MDEVICE", interception.listen_to_mouse)

interception.inputs.keyboard = kdevice
interception.inputs.mouse = mdevice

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
            # x = Input(type=INPUT_KEYBOARD, ki=KeyboardInput(wVk=KEY_MAP[key]))
            # user32.SendInput(1, ctypes.byref(x), ctypes.sizeof(x))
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
            # x = Input(type=INPUT_KEYBOARD, ki=KeyboardInput(wVk=KEY_MAP[key], dwFlags=KEYEVENTF_KEYUP))
            # user32.SendInput(1, ctypes.byref(x), ctypes.sizeof(x))
            interception.key_up(key, None, 3)
        else:
            interception.key_up(key)
       


@utils.run_if_enabled
def press(key, n, down_time=0.065, up_time=0.065):
    """
    Presses KEY N times, holding it for DOWN_TIME seconds, and releasing for UP_TIME seconds.
    :param key:         The keyboard input to press.
    :param n:           Number of times to press KEY.
    :param down_time:   Duration of down-press (in seconds).
    :param up_time:     Duration of release (in seconds).
    :return:            None
    """

    # interception.press(key, n, down_time + up_time)
    for _ in range(n):
        key_down(key)
        time.sleep(down_time * (0.8 + 0.4 * random()))
        key_up(key)
        time.sleep(up_time * (0.8 + 0.4 * random()))


@utils.run_if_enabled
def click(position, button='left'):
    """
    Simulate a mouse click with BUTTON at POSITION.
    :param position:    The (x, y) position at which to click.
    :param button:      Either the left or right mouse button.
    :return:            None
    """

    if button not in ['left', 'right']:
        print(f"'{button}' is not a valid mouse button.")
    else:
        interception.move_to(position[0], position[1])
        if button == 'left':
            interception.left_click(1)
        else:
            interception.right_click(1)
       

def operational_press(key, n=1, down_time=0.065, up_time=0.065):
    """
    Presses KEY N times, holding it for DOWN_TIME seconds, and releasing for UP_TIME seconds.
    Only works when Auto Maple is disabled.
    :param key:         The keyboard input to press.
    :param n:           Number of times to press KEY.
    :param down_time:   Duration of down-press (in seconds).
    :param up_time:     Duration of release (in seconds).
    :return:            None
    """
    for _ in range(n):
        key_down(key)
        time.sleep(down_time * (0.8 + 0.4 * random()))
        key_up(key)
        time.sleep(up_time * (0.8 + 0.4 * random()))

def operational_click(position, button='left'):
    """
    Simulate a mouse click with BUTTON at POSITION.
    Only works when Auto Maple is disabled.
    :param position:    The (x, y) position at which to click.
    :param button:      Either the left or right mouse button.
    :return:            None
    """ 
    if button not in ['left', 'right']:
        print(f"'{button}' is not a valid mouse button.")
    else:
        interception.move_to(position[0], position[1])
        time.sleep(0.7)
        if button == 'left':
            interception.left_click(1)
        else:
            interception.right_click(1)

def check_held_keys():
    """Check what keys are currently held down."""
    held_keys = []
    common_keys = ['w', 'a', 's', 'd', 'up', 'down', 'left', 'right', 
                #   'shift', 'ctrl', 'alt', 'space', 'enter', 'tab',
                  'q', 'e', 'r', 't', 'y', 'u', 'i', 'o', 'p',
                  'f', 'g', 'h', 'j', 'k', 'l', 'z', 'x', 'c', 'v', 'b', 'n', 'm',
                  '1', '2', '3', '4', '5', '6', '7', '8', '9', '0']
    
    for key in common_keys:
        if keyboard.is_pressed(key):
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
        except:
            pass