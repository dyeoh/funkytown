"""The error box the game client shows before it exits, found among the desktop's windows (Windows only).

The client says "The connection to the server has ended." and the like in a native dialog (class
``#32770``) that is not part of the game's picture: no captured frame shows it. Any such dialog of
the client's process counts; the wording varies, so it is reported and not compared.

Ported from the legacy ``src/login/launcher_screen.py`` (``find_client_error_dialog``) and held to
it by ``tests/parity/test_client_dialog_parity.py``: as there, the first running process of that
name is taken for the client. It only looks: nothing is sent to a window.
"""

from __future__ import annotations

import ctypes
import sys
from ctypes import wintypes
from dataclasses import dataclass
from typing import Any, Protocol

from .window import DIALOG_CLASS, NOT_WINDOWS

CLIENT_PROCESS = "MapleStory.exe"
TEXT_CLASS = "Static"
CLASS_NAME_CHARS = 257  # Windows allows 256, and the end
TEXT_CHARS = 512
PATH_CHARS = 260
NO_SNAPSHOT = ctypes.c_void_p(-1).value  # INVALID_HANDLE_VALUE
SNAP_PROCESSES = 0x00000002


@dataclass(frozen=True, slots=True)
class ClientDialog:
    """A native dialog of the client, and what it says."""

    hwnd: int
    text: str


class Desktop(Protocol):
    """What is asked of the desktop. ``WindowsDesktop`` is the real one; tests put their own in."""

    def process_id(self, name: str) -> int | None:
        """The id of the first running process called ``name``, in any case; None when there is none."""
        ...

    def top_windows(self, process_id: int) -> list[int]:
        """The visible top-level windows of a process."""
        ...

    def children(self, hwnd: int) -> list[int]:
        """Every window inside ``hwnd``."""
        ...

    def class_name(self, hwnd: int) -> str:
        """A window's class."""
        ...

    def text(self, hwnd: int) -> str:
        """A window's text."""
        ...


def find_client_dialog(desktop: Desktop, process: str = CLIENT_PROCESS) -> ClientDialog | None:
    """The client's first native dialog with its text, or None: no client, or none of its windows is one."""
    process_id = desktop.process_id(process)
    if process_id is None:
        return None
    for hwnd in desktop.top_windows(process_id):
        if desktop.class_name(hwnd) != DIALOG_CLASS:
            continue
        texts = [desktop.text(child).strip() for child in desktop.children(hwnd) if _holds_text(desktop, child)]
        return ClientDialog(hwnd, " ".join(text for text in texts if text))
    return None


def _holds_text(desktop: Desktop, hwnd: int) -> bool:
    return desktop.class_name(hwnd) == TEXT_CLASS


class _ProcessEntry(ctypes.Structure):
    """``PROCESSENTRY32W``."""

    _fields_ = (
        ("dwSize", wintypes.DWORD),
        ("cntUsage", wintypes.DWORD),
        ("th32ProcessID", wintypes.DWORD),
        ("th32DefaultHeapID", ctypes.c_size_t),  # a ULONG_PTR
        ("th32ModuleID", wintypes.DWORD),
        ("cntThreads", wintypes.DWORD),
        ("th32ParentProcessID", wintypes.DWORD),
        ("pcPriClassBase", wintypes.LONG),
        ("dwFlags", wintypes.DWORD),
        ("szExeFile", ctypes.c_wchar * PATH_CHARS),
    )


class WindowsDesktop:
    """The real desktop. Raises ``OSError`` when it is made on another system.

    The libraries are opened for this object alone, so the argument types it sets are its own and
    no other user of ``ctypes.windll`` in the process sees them.
    """

    # Declared here and not in ``__init__``: on another system the type checker takes everything
    # after the platform check for unreachable, and would not know these names.
    _user: Any
    _kernel: Any
    _callback: Any

    def __init__(self) -> None:
        if sys.platform != "win32":
            raise OSError(NOT_WINDOWS)
        self._user = ctypes.WinDLL("user32")
        self._kernel = ctypes.WinDLL("kernel32")
        self._callback = ctypes.WINFUNCTYPE(wintypes.BOOL, wintypes.HWND, wintypes.LPARAM)
        self._declare()

    def _declare(self) -> None:
        """The handles' types: without them a 64-bit handle would be cut to 32 bits."""
        user, kernel = self._user, self._kernel
        user.EnumWindows.argtypes = [self._callback, wintypes.LPARAM]
        user.EnumChildWindows.argtypes = [wintypes.HWND, self._callback, wintypes.LPARAM]
        user.GetWindowThreadProcessId.argtypes = [wintypes.HWND, ctypes.POINTER(wintypes.DWORD)]
        user.IsWindowVisible.argtypes = [wintypes.HWND]
        for read in (user.GetClassNameW, user.GetWindowTextW):
            read.argtypes = [wintypes.HWND, wintypes.LPWSTR, ctypes.c_int]
            read.restype = ctypes.c_int
        kernel.CreateToolhelp32Snapshot.argtypes = [wintypes.DWORD, wintypes.DWORD]
        kernel.CreateToolhelp32Snapshot.restype = wintypes.HANDLE
        for step in (kernel.Process32FirstW, kernel.Process32NextW):
            step.argtypes = [wintypes.HANDLE, ctypes.POINTER(_ProcessEntry)]
            step.restype = wintypes.BOOL
        kernel.CloseHandle.argtypes = [wintypes.HANDLE]
        for answer in (user.EnumWindows, user.EnumChildWindows, user.IsWindowVisible, kernel.CloseHandle):
            answer.restype = wintypes.BOOL
        user.GetWindowThreadProcessId.restype = wintypes.DWORD

    def process_id(self, name: str) -> int | None:
        """See ``Desktop``."""
        snapshot = self._kernel.CreateToolhelp32Snapshot(SNAP_PROCESSES, 0)
        if snapshot is None or snapshot == NO_SNAPSHOT:
            return None
        try:
            entry = _ProcessEntry()
            entry.dwSize = ctypes.sizeof(_ProcessEntry)
            more = self._kernel.Process32FirstW(snapshot, ctypes.byref(entry))
            while more:
                if entry.szExeFile.lower() == name.lower():
                    return int(entry.th32ProcessID)
                more = self._kernel.Process32NextW(snapshot, ctypes.byref(entry))
            return None
        finally:
            self._kernel.CloseHandle(snapshot)

    def top_windows(self, process_id: int) -> list[int]:
        """See ``Desktop``."""
        found: list[int] = []

        def note(hwnd: int, _parameter: int) -> bool:
            owner = wintypes.DWORD()
            if not self._user.GetWindowThreadProcessId(hwnd, ctypes.byref(owner)):
                return True  # the window has gone meanwhile
            if owner.value == process_id and self._user.IsWindowVisible(hwnd):
                found.append(hwnd)
            return True

        self._user.EnumWindows(self._callback(note), 0)
        return found

    def children(self, hwnd: int) -> list[int]:
        """See ``Desktop``."""
        found: list[int] = []

        def note(child: int, _parameter: int) -> bool:
            found.append(child)
            return True

        self._user.EnumChildWindows(hwnd, self._callback(note), 0)
        return found

    def class_name(self, hwnd: int) -> str:
        """See ``Desktop``."""
        buffer = ctypes.create_unicode_buffer(CLASS_NAME_CHARS)
        self._user.GetClassNameW(hwnd, buffer, CLASS_NAME_CHARS)
        return buffer.value

    def text(self, hwnd: int) -> str:
        """See ``Desktop``."""
        buffer = ctypes.create_unicode_buffer(TEXT_CHARS)
        self._user.GetWindowTextW(hwnd, buffer, TEXT_CHARS)
        return buffer.value
