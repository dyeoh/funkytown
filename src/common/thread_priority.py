"""Windows priority of the calling thread.

A figure round has one thread that must not wait (the cursor, 100 Hz), one
that should not (the tracker) and several that may (image writers, evidence).
On the first live round (Maple 2026-12-09) they all ran at the same priority
and the tracker took 180 ms a frame.

Thread priorities only: the process stays at normal, because the capture and
the game client's own rendering share the guest's four cores with us. Never
realtime. A priority ends with its thread, so there is nothing to restore.
Every call is a no-op where it cannot work (not Windows, call refused).
"""

import ctypes

HIGHEST, ABOVE_NORMAL, NORMAL, BELOW_NORMAL, LOWEST = 2, 1, 0, -1, -2
_READ_FAILED = 0x7FFFFFFF           # THREAD_PRIORITY_ERROR_RETURN


def set_current(priority):
    """Give the calling thread PRIORITY (one of the constants above); True when it took."""
    try:
        kernel32 = ctypes.windll.kernel32
        kernel32.GetCurrentThread.restype = ctypes.c_void_p
        kernel32.SetThreadPriority.argtypes = [ctypes.c_void_p, ctypes.c_int]
        return bool(kernel32.SetThreadPriority(kernel32.GetCurrentThread(), int(priority)))
    except (AttributeError, OSError):
        return False


def current():
    """The calling thread's priority, or None where it cannot be read."""
    try:
        kernel32 = ctypes.windll.kernel32
        kernel32.GetCurrentThread.restype = ctypes.c_void_p
        kernel32.GetThreadPriority.argtypes = [ctypes.c_void_p]
        priority = int(kernel32.GetThreadPriority(kernel32.GetCurrentThread()))
        return None if priority == _READ_FAILED else priority
    except (AttributeError, OSError):
        return None
