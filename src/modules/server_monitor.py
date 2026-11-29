"""
Auto-Server Status Monitor & Client Launcher
=============================================

Periodically polls maplestatus.info's public API to check if MapleStorySEA
servers are online. If the server is online and the game client is closed,
it automatically launches the game client and triggers the login flow.
"""

import json
import os
import subprocess
import threading
import time
import urllib.request

import win32com.client as win32_client

from src.common import config
from src.common.bot_state import BotState
from src.common.local_settings import local_settings
from src.login.launcher_screen import PATCHER_PROCESS_NAME, launcher_screen

MS_EXECUTABLE_NAME = "MapleStory.exe"
MS_INSTALL_DIR_NAME = "MapleStorySEA"
MS_PATH_CACHE_KEY = "server_monitor.ms_exe_path"


class ServerMonitor:
    """Daemon monitor to detect MapleStorySEA status and auto-launch the client."""

    POST_PATCH_LAUNCH_GRACE_SEC = 15  # Time to let the patcher auto-relaunch before we do it ourselves
    LOGIN_DETECT_FAST_WINDOW_SEC = 15  # How long to poll fast for the login screen after the window appears
    LAUNCH_TIMEOUT_SEC = 30  # Max time to wait for the window after launch_game() before treating it as failed
    # After PLAY the patcher should hand over to the client within seconds. It can
    # instead start another pass and hang ("Receiving the version info. 0 KB").
    PATCH_STALL_AFTER_PLAY_SEC = 180
    TASKKILL_TIMEOUT_SEC = 10

    def __init__(self, check_interval_sec: int = 60, patch_poll_interval_sec: int = 3):
        self.check_interval = check_interval_sec
        self.patch_poll_interval = patch_poll_interval_sec
        self.enabled = True
        self.running = False
        self.server_online = None
        self._thread = None
        self._last_state_online = None
        self._was_patching = False
        self._patch_finished_at = None
        self._play_clicked = False
        self._play_clicked_at = None
        self._window_appeared_at = None
        self._client_launched_by_us = False
        self._launched_at = None
        self._handled_error_hwnd = None

    def start(self):
        """Start the background monitoring thread."""
        if self.running:
            return
        self.running = True
        self._thread = threading.Thread(target=self._run, daemon=True)
        self._thread.start()
        print("[ServerMonitor] Background thread started.")

    def stop(self):
        """Stop monitoring."""
        self.running = False

    def check_sea_online(self) -> bool:
        """Poll the MapleStatus.info API for MapleStorySEA status."""
        try:
            url = "https://maplestatus.info/api/games/maplestory/sea/worlds/servers"
            req = urllib.request.Request(url, headers={"User-Agent": "Mozilla/5.0"})
            with urllib.request.urlopen(req, timeout=5) as response:
                data = json.loads(response.read().decode())
                # Scan worlds list for the 'login' category
                for world in data:
                    if world.get("info", {}).get("_id") == "login":
                        # If any login gateway is online, servers are up
                        for srv in world.get("data", []):
                            if srv.get("status") == 1:
                                return True
        except Exception:
            # Silent fallback during transient DNS or network outages
            pass
        return False

    def _auto_detect_ms_path(self) -> str | None:
        """Locate MapleStory.exe, preferring a previously cached path.

        Falls back to scanning every local user's Desktop (covers any
        Windows account, not just a hardcoded list of names) plus common
        install directories, then a last-resort recursive search under
        each user's Desktop for a MapleStorySEA folder. The result is
        cached in local_settings so subsequent lookups skip the scan.
        """
        cached_path = local_settings.get(MS_PATH_CACHE_KEY)
        if cached_path and os.path.isfile(cached_path):
            return cached_path

        users_root = os.path.join(os.environ.get("SYSTEMDRIVE", "C:") + os.sep, "Users")
        candidates = []

        try:
            user_dirs = os.listdir(users_root)
        except OSError:
            user_dirs = []

        for user_dir in user_dirs:
            desktop = os.path.join(users_root, user_dir, "Desktop")
            candidates.append(os.path.join(desktop, MS_INSTALL_DIR_NAME, MS_EXECUTABLE_NAME))
            candidates.append(os.path.join(desktop, "MapleStory", MS_EXECUTABLE_NAME))

        candidates += [
            f"C:\\{MS_INSTALL_DIR_NAME}\\{MS_EXECUTABLE_NAME}",
            f"C:\\Program Files\\{MS_INSTALL_DIR_NAME}\\{MS_EXECUTABLE_NAME}",
            f"C:\\Program Files (x86)\\{MS_INSTALL_DIR_NAME}\\{MS_EXECUTABLE_NAME}",
            f"C:\\Program Files\\Wizet\\{MS_INSTALL_DIR_NAME}\\{MS_EXECUTABLE_NAME}",
            f"C:\\Program Files (x86)\\Wizet\\{MS_INSTALL_DIR_NAME}\\{MS_EXECUTABLE_NAME}",
        ]

        for path in candidates:
            if os.path.isfile(path):
                local_settings.set(MS_PATH_CACHE_KEY, path)
                local_settings.save()
                return path

        # Many installs are only reachable via a desktop .lnk shortcut (e.g.
        # Nexon/Wizet installers place the exe under Program Files\Wizet\...
        # and only add a shortcut to the desktop). Resolve those shortcuts'
        # targets before falling back to a full recursive walk.
        for user_dir in user_dirs:
            desktop = os.path.join(users_root, user_dir, "Desktop")
            found = self._resolve_ms_shortcut(desktop)
            if found:
                local_settings.set(MS_PATH_CACHE_KEY, found)
                local_settings.save()
                return found

        # Last resort: recursively search each user's Desktop, in case the
        # MapleStorySEA folder was renamed or nested (e.g. inside a shortcut
        # target folder) rather than sitting directly under Desktop.
        for user_dir in user_dirs:
            desktop = os.path.join(users_root, user_dir, "Desktop")
            found = self._find_ms_exe(desktop)
            if found:
                local_settings.set(MS_PATH_CACHE_KEY, found)
                local_settings.save()
                return found

        return None

    @staticmethod
    def _resolve_ms_shortcut(desktop_dir: str) -> str | None:
        """Resolve any MapleStory-named .lnk on desktop_dir to its exe target."""
        if not os.path.isdir(desktop_dir):
            return None

        try:
            entries = os.listdir(desktop_dir)
        except OSError:
            return None

        shell = None
        for entry in entries:
            if not entry.lower().endswith(".lnk") or "maplestory" not in entry.lower():
                continue
            if shell is None:
                shell = win32_client.Dispatch("WScript.Shell")
            try:
                target = shell.CreateShortCut(os.path.join(desktop_dir, entry)).TargetPath
            except Exception:
                continue
            if target and target.lower().endswith(MS_EXECUTABLE_NAME.lower()) and os.path.isfile(target):
                return target
        return None

    @staticmethod
    def _find_ms_exe(root_dir: str, max_depth: int = 3) -> str | None:
        """Recursively search root_dir (bounded by max_depth) for MapleStory.exe."""
        if not os.path.isdir(root_dir):
            return None

        base_depth = root_dir.rstrip(os.sep).count(os.sep)
        for dirpath, _dirnames, filenames in os.walk(root_dir):
            depth = dirpath.rstrip(os.sep).count(os.sep) - base_depth
            if depth > max_depth:
                _dirnames[:] = []
                continue
            if MS_EXECUTABLE_NAME in filenames:
                return os.path.join(dirpath, MS_EXECUTABLE_NAME)
        return None

    def launch_game(self) -> bool:
        """Launch the MapleStory client and transition internal state."""
        ms_path = self._auto_detect_ms_path()
        if not ms_path:
            print("[ServerMonitor] ERROR: MapleStory.exe could not be auto-detected!")
            return False

        print(f"[ServerMonitor] Launching MapleStory client: {ms_path}")

        try:
            subprocess.Popen(ms_path, cwd=os.path.dirname(ms_path))
            self._client_launched_by_us = True
            self._launched_at = time.time()

            # Client process has spawned but the login screen isn't up yet;
            # _run() promotes this to BotState.LOGIN once it detects it, or
            # times out and retries (LAUNCH_TIMEOUT_SEC) if Popen succeeded
            # but no window ever appeared.
            config.state_manager.set_state(BotState.LAUNCHING)
            print("[ServerMonitor] Transitioned state to BotState.LAUNCHING.")
            return True
        except Exception as e:
            print(f"[ServerMonitor] ERROR: Failed to launch process: {e}")
            return False

    def _patcher_stalled(self) -> bool:
        """True if the patcher is still up long after PLAY was clicked."""
        if not self._play_clicked or self._play_clicked_at is None:
            return False
        return time.time() - self._play_clicked_at > self.PATCH_STALL_AFTER_PLAY_SEC

    def _kill_stalled_patcher(self):
        """End a hung Patcher.exe; the post-patch fallback then launches the client."""
        print(f"[ServerMonitor] Patcher still running {self.PATCH_STALL_AFTER_PLAY_SEC}s "
              "after PLAY -- assuming it hung. Ending it and relaunching the client.")
        try:
            subprocess.run(['taskkill', '/IM', PATCHER_PROCESS_NAME, '/F'],
                           capture_output=True, timeout=self.TASKKILL_TIMEOUT_SEC, check=False)
        except (OSError, subprocess.TimeoutExpired) as e:
            print(f"[ServerMonitor] ERROR: could not end {PATCHER_PROCESS_NAME}: {e}")
        self._play_clicked_at = None

    def _handle_client_error_dialog(self) -> bool:
        """Close a fatal client error box and queue a relaunch. True if one was handled.

        The client shows e.g. "The connection to the server has ended." as a
        native MessageBox titled "MapleStory", then exits once it's dismissed.
        """
        dialog = launcher_screen.find_client_error_dialog()
        if dialog is None or dialog.hwnd == self._handled_error_hwnd:
            return False
        self._handled_error_hwnd = dialog.hwnd
        print(f'[ServerMonitor] Client error dialog: "{dialog.text}" -- '
              "closing the client and relaunching.")
        if not launcher_screen.close_client_error_dialog(dialog):
            print("[ServerMonitor] ERROR: client did not exit after its error dialog.")
        config.state_manager.set_state(BotState.CLIENT_CLOSED)
        self._window_appeared_at = None
        self._client_launched_by_us = False
        self._launched_at = None
        self._last_state_online = None  # relaunch on the next online check
        return True

    def _run(self):
        """Core monitoring loop."""
        # Wait a short moment during initial bot startup
        time.sleep(5)

        while self.running:
            if not self.enabled:
                time.sleep(5)
                continue

            if self._handle_client_error_dialog():
                continue

            game_open = launcher_screen.is_client_window_open()

            # If the game client is closed, synchronize state machine with game state
            if not game_open:
                # Client is still patching: it will become the MapleStory
                # window once done, so skip launch attempts and state resets.
                if launcher_screen.is_patching():
                    if not self._was_patching:
                        print("[ServerMonitor] Client is patching. Waiting for it to finish...")
                        self._was_patching = True
                        self._last_state_online = None
                        self._play_clicked = False
                    config.state_manager.set_state(BotState.CLIENT_PATCHING)

                    # The patcher process stays alive after the download
                    # finishes, sitting on a "ready to play" screen — there's
                    # no process-exit signal for that. launcher_screen detects
                    # it via its native "The patch is done." control.
                    if not self._play_clicked and launcher_screen.click_play():
                        print("[ServerMonitor] Patch download complete. Clicked PLAY.")
                        self._play_clicked = True
                        self._play_clicked_at = time.time()

                    if self._patcher_stalled():
                        self._kill_stalled_patcher()

                    # Poll faster than the normal check interval so patch
                    # completion (Patcher.exe exiting) is noticed quickly.
                    time.sleep(self.patch_poll_interval)
                    continue

                if self._was_patching:
                    print("[ServerMonitor] Patch finished. Waiting for the client window...")
                    self._was_patching = False
                    self._patch_finished_at = time.time()
                    self._play_clicked = False

                # Fallback: some patchers exit without auto-relaunching the
                # client. If the window still hasn't appeared a while after
                # patching ended, launch it ourselves rather than waiting forever.
                if (self._patch_finished_at is not None
                        and time.time() - self._patch_finished_at > self.POST_PATCH_LAUNCH_GRACE_SEC):
                    print("[ServerMonitor] Client did not reappear after patching. "
                          "Launching it directly...")
                    self._patch_finished_at = None
                    self.launch_game()
                    time.sleep(self.patch_poll_interval)
                    continue

                # While genuinely mid-launch (Popen fired, window not up yet),
                # leave state alone — it's expected to be closed right now.
                # But if the window never shows up (Popen "succeeded" but the
                # process crashed immediately, or something blocked it),
                # nothing else was retrying this — the only retry trigger is
                # an offline->online edge, which won't refire on its own.
                if config.state_manager.state == BotState.LAUNCHING:
                    if (self._launched_at is not None
                            and time.time() - self._launched_at > self.LAUNCH_TIMEOUT_SEC):
                        print(f"[ServerMonitor] Client window did not appear within "
                              f"{self.LAUNCH_TIMEOUT_SEC}s of launching — treating as "
                              "failed, will retry.")
                        self._launched_at = None
                        config.state_manager.set_state(BotState.CLIENT_CLOSED)
                        self._last_state_online = None  # force re-launch on next check
                        continue
                    time.sleep(self.patch_poll_interval)
                    continue

                # Force state to CLIENT_CLOSED if it was previously active
                # (e.g. game crashed or was closed) and not mid login flow.
                if (config.state_manager.state != BotState.CLIENT_CLOSED
                        and not config.state_manager.is_in_login_flow()):
                    print("[ServerMonitor] MapleStory window is closed. "
                          "Transitioning bot state to BotState.CLIENT_CLOSED.")
                    config.state_manager.set_state(BotState.CLIENT_CLOSED)
                    self._window_appeared_at = None
                    # The launch left this True and the pre-login branch never
                    # clears it, so without this a client that closes before
                    # login is never relaunched (launch fires on None/False only).
                    self._last_state_online = None

                # Closed state = MapleStorySEA not launched. Check server status and launch it if online
                if config.state_manager.state == BotState.CLIENT_CLOSED:
                    online = self.check_sea_online()
                    self.server_online = online

                    if online:
                        if self._last_state_online is False or self._last_state_online is None:
                            print("[ServerMonitor] MapleStorySEA is ONLINE and client is closed. "
                                  "Launching client...")
                            self.launch_game()
                        self._last_state_online = True
                    else:
                        if self._last_state_online is True or self._last_state_online is None:
                            print("[ServerMonitor] MapleStorySEA is currently OFFLINE / MAINTENANCE. "
                                  "Waiting for online status to launch...")
                        self._last_state_online = False
            else:
                # Game window exists. If we were still in a pre-login state,
                # this is the first tick the window showed up: identify
                # exactly which screen it landed on so the right BotState
                # (which triggers the existing auto-login listener) gets set
                # instead of waiting silently.
                if config.state_manager.is_pre_login():
                    self._was_patching = False
                    self._patch_finished_at = None

                    if config.state_manager.state != BotState.CLIENT_LAUNCHED:
                        print("[ServerMonitor] Client window is open. Identifying screen...")
                        config.state_manager.set_state(BotState.CLIENT_LAUNCHED)

                    if self._window_appeared_at is None:
                        self._window_appeared_at = time.time()

                    # Check which login-flow screen is actually showing
                    # first — it's the authoritative signal. detect_login_phase()
                    # moves the mouse cursor out of the way before template
                    # matching, so avoid polling this forever at a fast
                    # interval — that reads as the cursor repeatedly jumping
                    # to the game window. Only poll fast for a short window
                    # right after the client window appears (when a
                    # login-flow screen is imminent); back off to the slow
                    # interval if it's taking longer.
                    detected_state = launcher_screen.detect_login_phase()
                    if detected_state is not None:
                        print(f"[ServerMonitor] {detected_state.value} screen detected. "
                              f"Transitioning bot state to BotState.{detected_state.name}.")
                        config.state_manager.set_state(detected_state)
                        self._window_appeared_at = None
                    else:
                        # No login-flow screen detected. The client may
                        # already have been open and logged in before this
                        # bot process started (e.g. started manually ahead
                        # of time). capture.ready only becomes True once the
                        # minimap is successfully calibrated, which only
                        # happens in-game, so it's a reasonable "already past
                        # login" fallback signal — but only when the client
                        # is one we never launched ourselves, and only once
                        # the login screens have already been ruled out
                        # above (capture has occasionally mis-calibrated
                        # against login-screen UI elements, which would
                        # otherwise skip a genuine login screen straight to
                        # IDLE). capture.ready never resets once set, so
                        # after a crash mid-session that WE relaunch, it
                        # would still read stale-True even though the
                        # relaunched client is genuinely sitting at a fresh
                        # login screen — _client_launched_by_us guards that.
                        if (not self._client_launched_by_us
                                and config.capture is not None and config.capture.ready):
                            print("[ServerMonitor] Client is already in-game. "
                                  "Transitioning bot state to BotState.IDLE.")
                            config.state_manager.set_state(BotState.IDLE)
                            self._window_appeared_at = None
                            self._last_state_online = None
                            time.sleep(self.check_interval)
                            continue

                        fast_window_elapsed = time.time() - self._window_appeared_at
                        if fast_window_elapsed < self.LOGIN_DETECT_FAST_WINDOW_SEC:
                            time.sleep(self.patch_poll_interval)
                        else:
                            time.sleep(self.check_interval)
                        continue

                self._last_state_online = None

            time.sleep(self.check_interval)


# Global instance
server_monitor = ServerMonitor()
