# ruff: noqa: E501 (verbatim legacy lines)
"""Frozen copy of the legacy input code, for parity tests only.

Copied verbatim from ``legacy-baseline`` (main @ c59e09e6): from ``src/common/vkeys.py``
the mouse functions and the self-test, the key tables, ``key_down``/``key_up`` and the
mobbing and release functions; from ``src/common/key_state.py`` the key-code table and
``is_pressed``; from ``src/common/vm_detect.py`` the BIOS-string rule. The legacy copies
were deleted when the legacy bot adopted ``maple_input`` (ADR-0009); this file keeps what
they did, so ``test_input_parity.py`` can go on comparing the new code with it. Do not
edit it and do not import it outside ``tests/parity``.

Verbatim, except the lines marked ``# reference:``. Legacy imported the driver package,
the bot's config, its timing table and Windows itself at the top of the module; here
those names are stand-ins the test replaces (``interception``, ``config``, ``time``,
``ctypes``, ``user32``, ``detected_vm``), so that nothing is sent and the clock is the
test's. The timed presses and clicks (``press``, ``operational_click``, ``smooth_click``)
are not copied: they were not ported and still live in ``src/common/vkeys.py``.
"""

import ctypes  # reference: replaced by the test for SetCursorPos
import threading
import time  # reference: replaced by the test's clock
from types import SimpleNamespace

interception = None  # reference: was `import interception`; the test puts a stand-in for the package here
config = SimpleNamespace(cursor_owner=None)  # reference: was `from src.common import config`
user32 = None  # reference: was `ctypes.windll.user32` in key_state.py
timing = SimpleNamespace(describe=lambda: '[Timing] reference')  # reference: was `from src.common.timing import timing`


def vm_describe():  # reference: was `from src.common.vm_detect import describe as vm_describe`
    return '[VM] reference'


def detected_vm():  # reference: was `from src.common.vm_detect import detected_vm`
    return True


# --- src/common/vm_detect.py ----------------------------------------------------------------

_VM_MANUFACTURER_MARKERS = ('virtual', 'hyper-v', 'vmware', 'virtualbox')


def _looks_virtual(text):
    if not text:
        return False
    lowered = text.lower()
    return any(marker in lowered for marker in _VM_MANUFACTURER_MARKERS)


# --- src/common/key_state.py ----------------------------------------------------------------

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


key_state = SimpleNamespace(is_pressed=is_pressed)  # reference: vkeys.py called `key_state.is_pressed`


# --- src/common/vkeys.py --------------------------------------------------------------------

# Mouse: always the Interception driver (it moves the Hyper-V cursor too: Maple
# self-test, 2026-12-01). On a VM (BIOS strings, see vm_detect) the start-up
# self-test checks that the configured Interception mouse really moves the
# cursor and warns, naming the device that does, when it doesn't.
DEVICES_READY = threading.Event()   # set once the Interception devices are applied (devices.py)
DEVICES_WAIT_S = 30.0
MOUSE_SLOTS = range(10, 20)         # Interception mouse device indexes


def mouse_blocked():
    """True while another thread owns the mouse (config.cursor_owner): drop this call."""
    owner = config.cursor_owner
    return owner is not None and owner != threading.get_ident()


def mouse_move_to(x, y):
    """Move cursor to (x, y) through the Interception driver."""
    if mouse_blocked():
        return
    interception.move_to(x, y)


class _Point(ctypes.Structure):
    _fields_ = [('x', ctypes.c_long), ('y', ctypes.c_long)]


MOUSE_SELFTEST_POINTS = ((300, 300), (420, 360))
MOUSE_SELFTEST_TOLERANCE = 3
MOUSE_SELFTEST_SETTLE_S = 0.1


def _cursor():
    point = _Point()
    ctypes.windll.user32.GetCursorPos(ctypes.byref(point))
    return point.x, point.y


def cursor_position():
    """Screen cursor position (x, y)."""
    return _cursor()


def _lands(move):
    """True when ``move`` puts the cursor on every self-test point; raises what ``move`` raises."""
    for x, y in MOUSE_SELFTEST_POINTS:
        move(x, y)
        time.sleep(MOUSE_SELFTEST_SETTLE_S)
        got = _cursor()
        if abs(got[0] - x) > MOUSE_SELFTEST_TOLERANCE or abs(got[1] - y) > MOUSE_SELFTEST_TOLERANCE:
            return False
    return True


def _mouse_hwid(slot):
    """Hardware ID of an Interception device slot, or None (empty slot / older package)."""
    context = getattr(interception.inputs, '_g_context', None) or getattr(interception.inputs, 'interception', None)
    try:
        hwid = context.devices[slot].get_HWID()
    except Exception:
        return None
    return (hwid or '').strip('\x00').strip() or None


def _get_mouse():
    getter = getattr(interception.inputs, 'get_mouse', None)
    return getter() if getter else interception.inputs.mouse


def _set_mouse(slot):
    setter = getattr(interception.inputs, 'set_devices', None)
    if setter:
        setter(mouse=slot)
    else:
        interception.inputs.mouse = slot


def _probe_slots(configured, log):
    """{slot: moves?} for every Interception mouse slot with hardware; the configured one is restored."""
    verdicts = {}
    try:
        for slot in MOUSE_SLOTS:
            hwid = _mouse_hwid(slot)
            if hwid is None and slot != configured:   # the configured one is always tested
                continue
            hwid = hwid or 'no HWID'
            _set_mouse(slot)
            try:
                verdicts[slot] = _lands(interception.move_to)
            except Exception as e:
                log(f'[Input] interception mouse {slot} raised {e!r}')
                verdicts[slot] = False
            mark = ' (configured)' if slot == configured else ''
            log(f"[Input] interception mouse {slot}{mark} {hwid[:60]}: "
                f"{'moves the cursor' if verdicts[slot] else 'does NOT move it'}")
    finally:
        _set_mouse(configured)
    return verdicts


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
    configured = _get_mouse()
    start = _cursor()
    try:
        verdicts = _probe_slots(configured, log)
    finally:
        ctypes.windll.user32.SetCursorPos(*start)
    if verdicts.get(configured):
        return True
    working = [slot for slot, ok in verdicts.items() if ok]
    hint = f'; device(s) {working} do: recalibrate the mouse' if working else ''
    log(f'[!] Interception mouse {configured} does not move the cursor: mouse input will not work{hint}')
    return False


def mouse_left_click(count=1):
    """Left click through the Interception driver."""
    if mouse_blocked():
        return
    interception.left_click(count)


def mouse_right_click(count=1):
    """Right click through the Interception driver."""
    if mouse_blocked():
        return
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

# Alias map: normalize common alternative names to KEY_MAP keys.
# Keeps KEY_MAP clean (one canonical name per key) while accepting
# any reasonable spelling from callers or the API.
_KEY_ALIASES = {
    'escape': 'esc',
    'pageup': 'page up',
    'pagedown': 'page down',
    'capslock': 'caps lock',
    'caps': 'caps lock',
    'numlock': 'num lock',
    'scrolllock': 'scroll lock',
    'del': 'delete',
    'ins': 'insert',
    'bs': 'backspace',
    'return': 'enter',
    'control': 'ctrl',
}


def _normalize_key(key: str) -> str:
    """Normalize a key name to its canonical KEY_MAP form."""
    key = key.lower()
    return _KEY_ALIASES.get(key, key)


# The interception driver spells these names without the space; every other
# KEY_MAP name is spelled the same there. Sent as 'page up' the driver raised
# UnknownKeyError, so the key was never pressed.
_DRIVER_NAMES = {
    'page up': 'pageup',
    'page down': 'pagedown',
    'caps lock': 'capslock',
    'num lock': 'numlock',
    'scroll lock': 'scrolllock',
}


def _driver_key(key: str) -> str:
    """The interception driver's name for a canonical KEY_MAP key."""
    return _DRIVER_NAMES.get(key, key)


#################################
#           Functions           #
#################################
def key_down(key):
    """
    Simulates a key-down action. Can be cancelled by Bot.toggle_enabled.
    :param key:     The key to press.
    :return:        None
    """

    key = _normalize_key(key)
    if mouse_blocked():   # another thread owns the input (Lie Detector starburst): no new keys
        return
    if key not in KEY_MAP:
        print(f"Invalid keyboard input: '{key}'.")
    else:
        interception.key_down(_driver_key(key))



def key_up(key):
    """
    Simulates a key-up action. Cannot be cancelled by Bot.toggle_enabled.
    This is to ensure no keys are left in the 'down' state when the program pauses.
    :param key:     The key to press.
    :return:        None
    """

    key = _normalize_key(key)
    if key not in KEY_MAP:
        print(f"Invalid keyboard input: '{key}'.")
    else:
        interception.key_up(_driver_key(key))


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
