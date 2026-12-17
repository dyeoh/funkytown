"""Key and mouse input for the legacy bot: an adapter over maple_input (ADR-0009).

Every event goes through maple_input: the Interception driver backend and the
held-key guard. This module keeps the names the legacy bot calls and what is
legacy-only about them:

* the "mouse owner" rule (a Lie Detector solver owns the input; calls from
  other threads are dropped);
* print-and-ignore for an unknown key name;
* the pauses interception-python used to add after every event. The backend
  sends without them (roadmap R6 needs instant events), so they are added
  back here, to the millisecond, by ``_LegacyPacing``;
* the timed presses and clicks (``press``, ``operational_click``,
  ``smooth_click``, ...), which are not ported yet.
"""

import threading
import time
from random import random

from maple_core.timing import Deadline
from maple_input import devices as input_devices
from maple_input.backend import InputBackendError
from maple_input.driver import InterceptionBackend
from maple_input.guard import KeyGuard
from maple_input.keys import KEYS, canonical
from maple_input.keystate import WindowsKeyState, wait_for_press

from src.common import config, utils
from src.common.timing import timing
from src.common.vm_detect import describe as vm_describe
from src.common.vm_detect import detected_vm

#################################
#     Mouse (Interception)      #
#################################
# Mouse: always the Interception driver (it moves the Hyper-V cursor too: Maple
# self-test, 2026-12-01). On a VM (BIOS strings, see vm_detect) the start-up
# self-test checks that the configured Interception mouse really moves the
# cursor and warns, naming the device that does, when it doesn't.
DEVICES_READY = threading.Event()   # set once the Interception devices are applied (devices.py)
DEVICES_WAIT_S = 30.0

# What interception-python waited after each event it sent (its KEY_PRESS_DELAY and
# MOUSE_BUTTON_DELAY, and the interval of a multi-click). Every legacy timing was
# tuned with these in place.
KEY_PAUSE_S = 0.025
BUTTON_PAUSE_S = 0.03
CLICK_INTERVAL_S = 0.1

directions = {'left', 'down', 'up', 'right'}

# The keys release_all_keys asks Windows about: letters, digits and arrows. Not the
# modifiers, space, enter or tab (a person may be holding those).
SWEEP_KEYS = ('w', 'a', 's', 'd', 'up', 'down', 'left', 'right',
              'q', 'e', 'r', 't', 'y', 'u', 'i', 'o', 'p',
              'f', 'g', 'h', 'j', 'k', 'l', 'z', 'x', 'c', 'v', 'b', 'n', 'm',
              '1', '2', '3', '4', '5', '6', '7', '8', '9', '0')
READ_KEY_SLICE_S = 3600.0


class _LegacyPacing:
    """A backend that waits after each event as interception-python did, around one that does not."""

    name = 'interception'

    def __init__(self, backend):
        self._backend = backend

    def key_down(self, key):
        self._backend.key_down(key)
        time.sleep(KEY_PAUSE_S)

    def key_up(self, key):
        self._backend.key_up(key)
        time.sleep(KEY_PAUSE_S)

    def move_to(self, x, y):
        self._backend.move_to(x, y)

    def button_down(self, button):
        self._backend.button_down(button)
        time.sleep(BUTTON_PAUSE_S)

    def button_up(self, button):
        self._backend.button_up(button)
        time.sleep(BUTTON_PAUSE_S)

    def cursor_position(self):
        return self._backend.cursor_position()


class _Driver:
    """The Interception backend, opened when the first event is sent.

    Lifting mobbing keys when none is held, or asking which keys are down,
    sends nothing and must work on a machine without the driver.
    """

    name = 'interception'

    def __init__(self):
        self._opened = None
        self._lock = threading.Lock()

    def _open(self):
        if self._opened is None:
            with self._lock:
                if self._opened is None:
                    self._opened = InterceptionBackend()
        return self._opened

    def __getattr__(self, name):
        # key_down, key_up, move_to, button_down, button_up, cursor_position, set_cursor and
        # the device-slot calls: all the opened backend's
        return getattr(self._open(), name)


class _Input:
    """The driver backend, the same with legacy pacing, the guard over that, and Windows' key state."""

    def __init__(self, backend, key_state):
        self.backend = backend                  # instant: the self-test and the device slots
        self.paced = _LegacyPacing(backend)     # what every legacy key and click goes through
        self.key_state = key_state
        self.guard = KeyGuard(self.paced, key_state)


_input = None                  # built on first use
_input_lock = threading.Lock()
_key_state = WindowsKeyState()   # hotkeys read this; it needs no driver


def _in():
    """The process's input objects (the driver itself is opened when the first event is sent)."""
    global _input
    if _input is None:
        with _input_lock:
            if _input is None:
                _input = _Input(_Driver(), _key_state)
    return _input


def use_backend(backend, key_state=None):
    """Send through BACKEND from now on (tests); returns the input objects built on it."""
    global _input, _key_state
    if key_state is not None:
        _key_state = key_state
    _input = _Input(backend, _key_state)
    return _input


def _known(key):
    """The Key called KEY (aliases accepted), or None after saying that there is no such key."""
    name = canonical(key)
    found = KEYS.get(name)
    if found is None:
        print(f"Invalid keyboard input: '{name}'.")
    return found


def mouse_blocked():
    """True while another thread owns the mouse (config.cursor_owner): drop this call."""
    owner = config.cursor_owner
    return owner is not None and owner != threading.get_ident()


def mouse_move_to(x, y):
    """Move cursor to (x, y) through the Interception driver."""
    if mouse_blocked():
        return
    _in().paced.move_to(x, y)


def cursor_position():
    """Screen cursor position (x, y)."""
    return _in().backend.cursor_position()


def _clicks(button, count):
    """COUNT clicks of BUTTON where the cursor is, timed as interception-python's click() was."""
    paced = _in().paced
    for _ in range(count):
        paced.button_down(button)
        paced.button_up(button)
        if count > 1:
            time.sleep(CLICK_INTERVAL_S)


def mouse_left_click(count=1):
    """Left click through the Interception driver."""
    if mouse_blocked():
        return
    _clicks('left', count)


def mouse_right_click(count=1):
    """Right click through the Interception driver."""
    if mouse_blocked():
        return
    _clicks('right', count)


def mouse_selftest(log=print):
    """On a VM: does the configured Interception mouse move the cursor? Logs only.

    Waits for the saved devices, tries every Interception mouse slot, puts the
    device and cursor back. Returns True/False for the configured mouse, None
    off a VM (never moves the host's cursor).
    """
    log(vm_describe())
    log(timing.describe())
    if not detected_vm():
        return None
    if not DEVICES_READY.wait(DEVICES_WAIT_S):
        log(f'[Input] Interception devices not applied after {DEVICES_WAIT_S:.0f} s; testing the current ones')
    try:
        report = input_devices.mouse_selftest(_in().backend, virtual_machine=True)
    except InputBackendError as e:   # no driver, or no desktop to read the cursor from
        log(f'[!] Interception mouse self-test could not run: {e}')
        return False
    for slot in report.slots:
        if slot.error:
            log(f'[Input] interception mouse {slot.slot} raised {slot.error}')
        mark = ' (configured)' if slot.configured else ''
        log(f"[Input] interception mouse {slot.slot}{mark} {slot.hardware_id[:60]}: "
            f"{'moves the cursor' if slot.moves else 'does NOT move it'}")
    if report.ok:
        return True
    working = list(report.working)
    hint = f'; device(s) {working} do: recalibrate the mouse' if working else ''
    log(f'[!] Interception mouse {report.configured} does not move the cursor: mouse input will not work{hint}')
    return False


#################################
#           Functions           #
#################################
def key_down(key):
    """
    Simulates a key-down action. Can be cancelled by Bot.toggle_enabled.
    :param key:     The key to press.
    :return:        None
    """
    if mouse_blocked():   # another thread owns the input (Lie Detector starburst): no new keys
        return
    found = _known(key)
    if found is not None:
        _in().guard.down(found)


def key_up(key):
    """
    Simulates a key-up action. Cannot be cancelled by Bot.toggle_enabled.
    This is to ensure no keys are left in the 'down' state when the program pauses.
    :param key:     The key to press.
    :return:        None
    """
    found = _known(key)
    if found is not None:
        _in().guard.up(found)


def is_pressed(key):
    """True while KEY is down, whoever holds it (Windows' own key state). False for an unknown name."""
    found = KEYS.get(key.lower())
    return found is not None and _key_state.is_down(found)


def read_key():
    """Block until a key is pressed and let go again, and return its name (GUI key binding)."""
    while True:
        key = wait_for_press(_key_state, Deadline.after(READ_KEY_SLICE_S))
        if key is not None:
            return key.name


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
    if mouse_blocked():
        return

    from src.common.smooth_cursor import DEFAULT_CONFIG, FAST_CONFIG, PRECISE_CONFIG, smooth_move_to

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
# They are the guard's "holds": it remembers the wish to have them down,
# lifts them for a suspension and presses them again when it ends.
# =====================================================================
def hold_mobbing_key(key):
    """Start holding a mobbing key (user intent — e.g., KeyDownPB)."""
    found = _known(key)
    if found is not None:
        _in().guard.hold(found, send=not mouse_blocked())


def release_mobbing_key(key):
    """Stop holding a mobbing key (user intent — e.g., KeyUpPB)."""
    found = _known(key)
    if found is not None:
        _in().guard.release(found)


def release_all_mobbing_keys():
    """Temporarily release all held mobbing keys (system action).

    Nesting-safe: only physically releases on the outermost call.
    Call restore_all_mobbing_keys() when the interrupting action completes.

    Returns:
        True if keys were physically released, False otherwise.
    """
    return _in().guard.suspend()


def restore_all_mobbing_keys():
    """Re-press all mobbing keys after a temporary release.

    Nesting-safe: only physically restores on the outermost call.
    """
    guard = _in().guard
    if guard.suspended_now:
        guard.resume(send=not mouse_blocked())
        return
    # A restore with no release before it has always pressed the mobbing keys again.
    if not mouse_blocked():
        for key in guard.holds:
            guard.hold(key)


def clear_mobbing_keys():
    """Reset mobbing key state (e.g., on command book reload or bot stop)."""
    _in().guard.release_holds()


def check_held_keys():
    """Check what keys are currently held down."""
    return [key for key in SWEEP_KEYS if is_pressed(key)]


def release_all_keys():
    """Release all keys that are currently held down."""
    held_keys = check_held_keys()
    print(f"Keys currently held: {held_keys}")

    guard = _in().guard
    for key in held_keys:
        if guard.up(KEYS[key]):
            print(f"Released key: {key}")
        else:
            print(f"Failed to release key '{key}'")
