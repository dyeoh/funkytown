"""
Auto-Server Status Monitor & Client Launcher
=============================================

Periodically polls maplestatus.info's public API to check if MapleStorySEA
servers are online. If the server is online and the game client is closed,
it automatically launches the game client and triggers the login flow.
"""

import ctypes
import os
import subprocess
import urllib.request
import json
import threading
import time
from src.common import config
from src.common.bot_state import BotState
from src.common.events import event_bus

user32 = ctypes.windll.user32


class ServerMonitor:
    """Daemon monitor to detect MapleStorySEA status and auto-launch the client."""

    def __init__(self, check_interval_sec: int = 60):
        self.check_interval = check_interval_sec
        self.enabled = True
        self.running = False
        self._thread = None
        self._last_state_online = None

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

    def is_maplestory_open(self) -> bool:
        """Check if the MapleStory window currently exists."""
        return bool(user32.FindWindowW(None, "MapleStory"))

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
        except Exception as e:
            # Silent fallback during transient DNS or network outages
            pass
        return False

    def _auto_detect_ms_path(self) -> str:
        """Scan candidate desktop and system directories for MapleStory.exe."""
        try:
            username = os.getlogin()
        except Exception:
            username = "darren"

        candidates = [
            f"C:\\Users\\{username}\\Desktop\\MapleStorySEA\\MapleStory.exe",
            f"C:\\Users\\{username}\\Desktop\\MapleStory\\MapleStory.exe",
            "C:\\Users\\darren\\Desktop\\MapleStorySEA\\MapleStory.exe",
            "C:\\Users\\maple2\\Desktop\\MapleStorySEA\\MapleStory.exe",
            "C:\\Users\\shweg\\Desktop\\MapleStorySEA\\MapleStory.exe",
            "C:\\Users\\iamgaiaa\\Desktop\\MapleStorySEA\\MapleStory.exe",
            "C:\\MapleStorySEA\\MapleStory.exe",
            "C:\\Program Files\\MapleStorySEA\\MapleStory.exe",
            "C:\\Program Files (x86)\\MapleStorySEA\\MapleStory.exe",
        ]
        for path in candidates:
            if os.path.isfile(path):
                return path
        return None

    def launch_game(self) -> bool:
        """Launch the MapleStory client and transition internal state."""
        ms_path = self._auto_detect_ms_path()
        if not ms_path:
            print("[ServerMonitor] ERROR: MapleStory.exe could not be auto-detected!")
            event_bus.emit(
                "launch_error",
                {"error": "MapleStory.exe not found"},
                severity="error"
            )
            return False

        print(f"[ServerMonitor] Launching MapleStory client: {ms_path}")
        event_bus.emit("launch_start", {"path": ms_path})
        
        try:
            subprocess.Popen(ms_path, cwd=os.path.dirname(ms_path))
            
            # Transition to LOGIN state so character selection flow takes over
            config.state_manager.set_state(BotState.LOGIN)
            print("[ServerMonitor] Transitioned state to BotState.LOGIN.")
            return True
        except Exception as e:
            print(f"[ServerMonitor] ERROR: Failed to launch process: {e}")
            event_bus.emit("launch_error", {"error": str(e)}, severity="error")
            return False

    def _run(self):
        """Core monitoring loop."""
        # Wait a short moment during initial bot startup
        time.sleep(5)
        
        while self.running:
            if not self.enabled:
                time.sleep(5)
                continue

            game_open = self.is_maplestory_open()
            
            # If the game client is closed, synchronize state machine with game state
            if not game_open:
                # Force state to IDLE if it was previously active (e.g. game crashed or was closed)
                if config.state_manager.state != BotState.IDLE and not config.state_manager.is_in_login_flow():
                    print("[ServerMonitor] MapleStory window is closed. Transitioning bot state to BotState.IDLE.")
                    config.state_manager.set_state(BotState.IDLE)

                # Idle state = MapleStorySEA not launched. Check server status and launch it if online
                if config.state_manager.state == BotState.IDLE:
                    online = self.check_sea_online()
                    
                    if online:
                        if self._last_state_online is False or self._last_state_online is None:
                            print("[ServerMonitor] MapleStorySEA is ONLINE and client is closed. Launching client...")
                            self.launch_game()
                        self._last_state_online = True
                    else:
                        if self._last_state_online is True or self._last_state_online is None:
                            print("[ServerMonitor] MapleStorySEA is currently OFFLINE / MAINTENANCE. Waiting for online status to launch...")
                        self._last_state_online = False
            else:
                # Game is already open, keep monitor in stand-by
                self._last_state_online = None

            time.sleep(self.check_interval)


# Global instance
server_monitor = ServerMonitor()
