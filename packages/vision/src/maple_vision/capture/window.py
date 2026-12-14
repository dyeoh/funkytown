"""Finding the game window and measuring its client area (Windows only).

Everything downstream works in client-area pixels (ADR-0004). The captured
window image also holds the title bar and borders, so the client area's place
inside it is measured here: the client origin minus the origin of the
window's visible frame.
"""

from __future__ import annotations

import ctypes
import sys
from ctypes import wintypes
from typing import Any

from .backend import ClientGeometry

GAME_TITLE = "MapleStory"
DIALOG_CLASS = "#32770"  # the client's error boxes share its title; they are not the game
CLASS_NAME_CHARS = 64
DWMWA_EXTENDED_FRAME_BOUNDS = 9
DPI_PER_MONITOR_V2 = -4
NOT_WINDOWS = "window capture needs Windows"


def _user32() -> Any:
    if sys.platform != "win32":
        raise OSError(NOT_WINDOWS)
    return ctypes.windll.user32


def _class_name(hwnd: int) -> str:
    buffer = ctypes.create_unicode_buffer(CLASS_NAME_CHARS)
    _user32().GetClassNameW(hwnd, buffer, CLASS_NAME_CHARS)
    return buffer.value


def find_game_window(title: str = GAME_TITLE) -> int | None:
    """The handle of the game window titled ``title``, ignoring same-titled dialogs. None if absent."""
    user32 = _user32()
    find = user32.FindWindowExW
    find.restype = wintypes.HWND
    hwnd: int | None = find(None, None, None, title)
    while hwnd:
        if _class_name(hwnd) != DIALOG_CLASS:
            return hwnd
        hwnd = find(None, hwnd, None, title)
    return None


def exists(hwnd: int) -> bool:
    """True while ``hwnd`` is still a window."""
    return bool(_user32().IsWindow(hwnd))


def is_minimised(hwnd: int) -> bool:
    """True while the window is minimised (no images are composed for it)."""
    return bool(_user32().IsIconic(hwnd))


def _frame_origin(hwnd: int) -> tuple[int, int]:
    """Top-left of the window's visible frame on the screen: what the captured image starts at."""
    if sys.platform != "win32":
        raise OSError(NOT_WINDOWS)
    frame = wintypes.RECT()
    failed = ctypes.windll.dwmapi.DwmGetWindowAttribute(
        wintypes.HWND(hwnd), DWMWA_EXTENDED_FRAME_BOUNDS, ctypes.byref(frame), ctypes.sizeof(frame)
    )
    if failed:
        ctypes.windll.user32.GetWindowRect(wintypes.HWND(hwnd), ctypes.byref(frame))
    return frame.left, frame.top


def measure(hwnd: int) -> ClientGeometry | None:
    """The client area of ``hwnd`` now, or None when it has none (gone or minimised)."""
    user32 = _user32()
    client = wintypes.RECT()
    if not user32.GetClientRect(wintypes.HWND(hwnd), ctypes.byref(client)):
        return None
    width, height = client.right - client.left, client.bottom - client.top
    if width <= 0 or height <= 0:
        return None
    origin = wintypes.POINT(0, 0)
    if not user32.ClientToScreen(wintypes.HWND(hwnd), ctypes.byref(origin)):
        return None
    frame_left, frame_top = _frame_origin(hwnd)
    return ClientGeometry(
        width=width,
        height=height,
        screen_left=origin.x,
        screen_top=origin.y,
        offset_x=max(0, origin.x - frame_left),
        offset_y=max(0, origin.y - frame_top),
    )


def make_dpi_aware() -> bool:
    """Make this process per-monitor DPI aware, so rectangles and captures are physical pixels.

    Call it once at process start, before any window exists. Returns False
    when the awareness was already fixed (by a manifest or an earlier call).
    """
    return bool(_user32().SetProcessDpiAwarenessContext(ctypes.c_void_p(DPI_PER_MONITOR_V2)))
