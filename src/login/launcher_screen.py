"""
Launcher/Patcher Screen Detector
==================================

Detects the pre-login launcher (Wizet patcher) screens: the in-progress
patching state, its "ready to play" screen and PLAY button, and whether
the MapleStory client window itself has appeared.

This is intentionally NOT a ScreenInterface/UIInterface subclass
(src/common/ui_interfaces.py) — those assume detection via
config.capture.frame/config.capture.window (the MapleStory client's own
capture buffer), which doesn't correspond to anything during
CLIENT_PATCHING/LAUNCHING. The patcher is a wholly separate Win32 window,
detected via native process/window APIs (Toolhelp32, EnumWindows,
EnumChildWindows) and control text rather than template matching.
"""

import ctypes
import subprocess
import time
from ctypes import wintypes
from dataclasses import dataclass

from src.common.bot_state import BotState

user32 = ctypes.windll.user32
kernel32 = ctypes.windll.kernel32

PATCHER_PROCESS_NAME = "Patcher.exe"
PATCH_DONE_TEXT = "the patch is done"

CLIENT_PROCESS_NAME = "MapleStory.exe"
CLIENT_WINDOW_TITLE = "MapleStory"
DIALOG_CLASS = "#32770"  # native Win32 dialog / MessageBox
CLIENT_EXIT_TIMEOUT_SEC = 10
CLIENT_EXIT_POLL_SEC = 0.5
TASKKILL_TIMEOUT_SEC = 10

WM_CLOSE = 0x0010
BM_CLICK = 0x00F5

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
    """Detects and interacts with the pre-login launcher/patcher screens."""

    def find_client_window(self) -> int | None:
        """Return the game window, ignoring native dialogs that share its title.

        The client's fatal error boxes ("The connection to the server has
        ended.") are MessageBoxes titled "MapleStory" too, so a plain
        FindWindowW would latch onto them as if they were the game.
        """
        hwnd = user32.FindWindowExW(None, None, None, CLIENT_WINDOW_TITLE)
        while hwnd:
            if _class_name(hwnd) != DIALOG_CLASS:
                return hwnd
            hwnd = user32.FindWindowExW(None, hwnd, None, CLIENT_WINDOW_TITLE)
        return None

    def is_client_window_open(self) -> bool:
        """Check if the MapleStory game window currently exists."""
        return self.find_client_window() is not None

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

    def close_client_error_dialog(self, dialog: ClientErrorDialog) -> bool:
        """Press the dialog's button (or close it), then make sure the client exits.

        Uses posted messages, so it works without focus or a mouse. Returns
        True once MapleStory.exe is gone.
        """
        buttons = [c for c in _child_windows(dialog.hwnd) if _class_name(c) == "Button"]
        if buttons:
            user32.PostMessageW(buttons[0], BM_CLICK, 0, 0)
        else:
            user32.PostMessageW(dialog.hwnd, WM_CLOSE, 0, 0)
        if self._wait_client_exit(CLIENT_EXIT_TIMEOUT_SEC):
            return True
        print(f"[LauncherScreen] {CLIENT_PROCESS_NAME} still running after the error "
              f"dialog closed; ending it.")
        try:
            subprocess.run(['taskkill', '/IM', CLIENT_PROCESS_NAME, '/F'],
                           capture_output=True, timeout=TASKKILL_TIMEOUT_SEC, check=False)
        except (OSError, subprocess.TimeoutExpired) as e:
            print(f"[LauncherScreen] ERROR: could not end {CLIENT_PROCESS_NAME}: {e}")
        return self._wait_client_exit(CLIENT_EXIT_TIMEOUT_SEC)

    def _wait_client_exit(self, timeout_sec: float) -> bool:
        deadline = time.perf_counter() + timeout_sec
        while time.perf_counter() < deadline:
            if self._find_process_pid(CLIENT_PROCESS_NAME) is None:
                return True
            time.sleep(CLIENT_EXIT_POLL_SEC)
        return self._find_process_pid(CLIENT_PROCESS_NAME) is None

    def is_patching(self) -> bool:
        """Check if the Wizet patcher is currently running.

        The patcher runs as a separate 'Patcher.exe' process with an empty
        window title (class #32770), so it never satisfies
        is_client_window_open(). Detecting it lets callers distinguish
        "still patching" from "closed" while the client is not yet up.
        """
        return self._find_process_pid(PATCHER_PROCESS_NAME) is not None

    def find_play_button(self) -> tuple[int, int] | None:
        """Locate the patcher's PLAY button once patching has finished.

        The patch progress dialog is a native Win32 dialog (#32770); its
        child controls are real Win32 controls, not just rendered pixels.
        A Static control's window text literally reads "The patch is
        done." once ready, so this is detected via GetWindowText rather
        than template matching. The PLAY button itself has no text (it's
        custom-drawn), so it's identified as the largest enabled Button
        child (the close 'X' is a small square by comparison).

        Returns the button's screen-space center point, or None if the
        patcher isn't showing the "ready" screen.
        """
        hwnd = self._find_patcher_window()
        if hwnd is None:
            return None

        children = []

        def callback(child_hwnd, _lparam):
            children.append(child_hwnd)
            return True

        user32.EnumChildWindows(hwnd, _EnumChildProc(callback), 0)

        found_done_text = False
        best_button = None
        best_area = 0

        for child in children:
            buf = ctypes.create_unicode_buffer(256)
            user32.GetWindowTextW(child, buf, 256)
            cls = ctypes.create_unicode_buffer(64)
            user32.GetClassNameW(child, cls, 64)

            if cls.value == "Static" and PATCH_DONE_TEXT in buf.value.lower():
                found_done_text = True
            elif cls.value == "Button" and user32.IsWindowEnabled(child):
                rect = wintypes.RECT()
                user32.GetWindowRect(child, ctypes.byref(rect))
                area = (rect.right - rect.left) * (rect.bottom - rect.top)
                if area > best_area:
                    best_area = area
                    best_button = rect

        if not found_done_text or best_button is None:
            return None

        center_x = (best_button.left + best_button.right) // 2
        center_y = (best_button.top + best_button.bottom) // 2
        return (center_x, center_y)

    def click_play(self) -> bool:
        """Click the patcher's PLAY button if the "ready to play" screen is showing.

        Focuses the patcher window first (bare clicks land on whatever
        window happens to be foreground otherwise), waits briefly for the
        redraw, then clicks via the same Interception-driven click path
        used everywhere else in the bot.

        Returns True if the button was found and clicked, False if the
        patcher isn't showing the "ready" screen yet.
        """
        play_button = self.find_play_button()
        if play_button is None:
            return False

        patcher_hwnd = self._find_patcher_window()
        if patcher_hwnd:
            self._focus_window(patcher_hwnd)
            time.sleep(0.2)  # Let the window redraw as foreground before clicking

        from src.common.vkeys import operational_click
        operational_click(play_button)
        return True

    def focus_client_window(self) -> bool:
        """Bring the MapleStory client window to the foreground.

        Login-flow credential entry clicks at coordinates computed from the
        captured frame (bettercam/WGC capture backends can read a
        background window's pixels fine), but if the window isn't already
        foreground, Windows may route the click — and the keystrokes that
        follow it — to whatever window IS in front, or leave the game's
        own focus on its default field regardless of where the click
        landed. Call this before any credential/text entry on the login
        screens to make sure typed input actually reaches the intended
        field.
        """
        hwnd = self.find_client_window()
        if not hwnd:
            return False
        return self._focus_window(hwnd)

    def detect_login_phase(self) -> BotState | None:
        """Check which post-launch login-flow screen is currently visible.

        Checks login_screen, channel_selector, and character_select (each
        already does its own template matching against its own screen) in
        that order, short-circuiting on the first match — so callers only
        need to depend on this module for all pre-login/post-launch screen
        detection, rather than reaching into src.login.* directly (matches
        the lazy-import convention notifier.py uses).

        Returns the matching BotState, or None if the client hasn't reached
        any of these three screens yet (still loading, or already further
        along than character select).
        """
        from src.login.login_screen import login_screen
        if login_screen.is_active(use_cache=False):
            return BotState.LOGIN

        from src.login.channel_selector import channel_selector
        if channel_selector.is_active(use_cache=False):
            return BotState.LOGIN_CHANNEL_SELECT

        from src.login.character_select import character_select
        if character_select.is_active(use_cache=False):
            return BotState.LOGIN_CHARACTER_SELECT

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

    @staticmethod
    def _find_main_window(pid: int) -> int | None:
        """Return the first visible top-level window handle owned by pid."""
        found_hwnd = []

        def callback(hwnd, _lparam):
            window_pid = wintypes.DWORD()
            user32.GetWindowThreadProcessId(hwnd, ctypes.byref(window_pid))
            if window_pid.value == pid and user32.IsWindowVisible(hwnd):
                found_hwnd.append(hwnd)
                return False  # stop enumeration
            return True

        user32.EnumWindows(_EnumWindowsProc(callback), 0)
        return found_hwnd[0] if found_hwnd else None

    def _find_patcher_window(self) -> int | None:
        """Return the patcher's main window handle, if it's running."""
        pid = self._find_process_pid(PATCHER_PROCESS_NAME)
        if pid is None:
            return None
        return self._find_main_window(pid)

    @staticmethod
    def _focus_window(hwnd: int) -> bool:
        """Bring hwnd to the foreground, bypassing Windows' foreground-lock.

        A plain SetForegroundWindow() call is silently ignored by Windows
        when the calling process isn't already the foreground process (the
        common case here, since we're a separate Python process). Attaching
        our input thread to the target window's thread first is the
        standard workaround: it makes Windows treat the request as if it
        came from that thread itself.
        """
        if user32.IsIconic(hwnd):
            SW_RESTORE = 9
            user32.ShowWindow(hwnd, SW_RESTORE)

        target_thread_id = user32.GetWindowThreadProcessId(hwnd, None)
        current_thread_id = kernel32.GetCurrentThreadId()

        attached = False
        if target_thread_id != current_thread_id:
            attached = bool(user32.AttachThreadInput(current_thread_id, target_thread_id, True))

        try:
            user32.BringWindowToTop(hwnd)
            return bool(user32.SetForegroundWindow(hwnd))
        finally:
            if attached:
                user32.AttachThreadInput(current_thread_id, target_thread_id, False)


# Global instance
launcher_screen = LauncherScreen()
