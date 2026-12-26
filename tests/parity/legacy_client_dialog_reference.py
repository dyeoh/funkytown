# ruff: noqa
"""Frozen copy of the legacy search for the client's error box, for parity tests only.

Copied from ``src/login/launcher_screen.py`` at ``develop`` @ 6406f592. The legacy bot goes on using its own copy, which this
file does not replace: ``test_client_dialog_parity.py`` checks that the two still say the same, so a fix
in the legacy code is not forgotten here. Do not edit it and do not import it outside ``tests/parity``.

Verbatim, except the lines marked ``# reference:``. Only what looks is copied, not what
closes the box. Windows only, as legacy.
"""

import ctypes
from ctypes import wintypes
from dataclasses import dataclass

user32 = ctypes.windll.user32
kernel32 = ctypes.windll.kernel32

CLIENT_PROCESS_NAME = "MapleStory.exe"
DIALOG_CLASS = "#32770"  # native Win32 dialog / MessageBox
TH32CS_SNAPPROCESS = 0x00000002
MAX_PATH = 260

_EnumWindowsProc = ctypes.WINFUNCTYPE(wintypes.BOOL, wintypes.HWND, wintypes.LPARAM)
_EnumChildProc = ctypes.WINFUNCTYPE(wintypes.BOOL, wintypes.HWND, wintypes.LPARAM)


class _PROCESSENTRY32(ctypes.Structure):
    _fields_ = [
        ("dwSize", wintypes.DWORD),
        ("cntUsage", wintypes.DWORD),
        ("th32ProcessID", wintypes.DWORD),
        ("th32DefaultHeapID", ctypes.POINTER(ctypes.c_ulong)),
        ("th32ModuleID", wintypes.DWORD),
        ("cntThreads", wintypes.DWORD),
        ("th32ParentProcessID", wintypes.DWORD),
        ("pcPriClassBase", wintypes.LONG),
        ("dwFlags", wintypes.DWORD),
        ("szExeFile", ctypes.c_char * MAX_PATH),
    ]


@dataclass(frozen=True)
class ClientErrorDialog:
    """A native error box the client shows before it exits (e.g. connection ended)."""

    hwnd: int
    text: str


def _class_name(hwnd: int) -> str:
    buf = ctypes.create_unicode_buffer(64)
    user32.GetClassNameW(hwnd, buf, 64)
    return buf.value


def _window_text(hwnd: int) -> str:
    buf = ctypes.create_unicode_buffer(512)
    user32.GetWindowTextW(hwnd, buf, 512)
    return buf.value


def _child_windows(hwnd: int) -> list[int]:
    children = []

    def callback(child_hwnd, _lparam):
        children.append(child_hwnd)
        return True

    user32.EnumChildWindows(hwnd, _EnumChildProc(callback), 0)
    return children


class LauncherScreen:
    def find_client_error_dialog(self) -> ClientErrorDialog | None:
        """Return a native dialog owned by the client process, with its text.

        Any #32770 window from MapleStory.exe counts; the wording varies
        between disconnect variants, so it is reported rather than matched.
        """
        pid = self._find_process_pid(CLIENT_PROCESS_NAME)
        if pid is None:
            return None
        for hwnd in self._find_top_windows(pid):
            if _class_name(hwnd) != DIALOG_CLASS:
                continue
            texts = [_window_text(c) for c in _child_windows(hwnd) if _class_name(c) == "Static"]
            text = " ".join(t.strip() for t in texts if t.strip())
            return ClientErrorDialog(hwnd=hwnd, text=text)
        return None

    @staticmethod
    def _find_process_pid(process_name: str) -> int | None:
        """Return the PID of the first running process matching process_name."""
        snapshot = kernel32.CreateToolhelp32Snapshot(TH32CS_SNAPPROCESS, 0)
        if snapshot == -1:
            return None

        try:
            entry = _PROCESSENTRY32()
            entry.dwSize = ctypes.sizeof(_PROCESSENTRY32)

            has_entry = kernel32.Process32First(snapshot, ctypes.byref(entry))
            while has_entry:
                if entry.szExeFile.decode(errors="ignore").lower() == process_name.lower():
                    return entry.th32ProcessID
                has_entry = kernel32.Process32Next(snapshot, ctypes.byref(entry))
            return None
        finally:
            kernel32.CloseHandle(snapshot)

    @staticmethod
    def _find_top_windows(pid: int) -> list[int]:
        """Every visible top-level window handle owned by pid."""
        found = []

        def callback(hwnd, _lparam):
            window_pid = wintypes.DWORD()
            user32.GetWindowThreadProcessId(hwnd, ctypes.byref(window_pid))
            if window_pid.value == pid and user32.IsWindowVisible(hwnd):
                found.append(hwnd)
            return True

        user32.EnumWindows(_EnumWindowsProc(callback), 0)
        return found
