"""The central program that ties all the modules together."""

# Release trigger for pipeline
import os
import sys
import time
import ctypes
import atexit
from typing import List, Tuple

# Set high-resolution timer on Windows (1ms granularity instead of default ~15ms).
# This makes all time.sleep() calls accurate, which is critical for:
# - 5ms walk poll intervals (were rounding up to 15ms)
# - 10/25ms probe timings (were unpredictable)
# - All movement timing across the entire codebase
if sys.platform == 'win32':
    ctypes.windll.winmm.timeBeginPeriod(1)
    atexit.register(ctypes.windll.winmm.timeEndPeriod, 1)

# Hide console window on Windows (logs will show in GUI)
if sys.platform == 'win32':
    ctypes.windll.user32.ShowWindow(ctypes.windll.kernel32.GetConsoleWindow(), 0)

# Set up early log capture before any other imports (captures startup messages for GUI)
from src.gui.view.logs import setup_early_capture
setup_early_capture()

from src.common.timing import timing  # Initialize timing system early
from src.modules.bot import Bot
from src.modules.capture import Capture
from src.modules.notifier import Notifier
from src.modules.listener import Listener
from src.modules.gui import GUI


# Register cleanup for interception driver handles.
# The driver's kernel handles must be closed to prevent orphaned filters
# that block keyboard input after exit.
from src.modules.gui import _cleanup_system_hooks
atexit.register(_cleanup_system_hooks)


#############################
#     Settings Directory    #
#############################
SETTINGS_DIR = '.settings'

def ensure_settings_directory():
    """Ensure the .settings directory exists for storing user configurations."""
    if not os.path.exists(SETTINGS_DIR):
        os.makedirs(SETTINGS_DIR)
        print(f"[✓] Created settings directory: {SETTINGS_DIR}")


#############################
#       Health Checks       #
#############################
def run_health_checks() -> Tuple[bool, List[str]]:
    """
    Run startup health checks to verify all systems are operational.
    
    :return: Tuple of (success, list of error messages)
    """
    errors: List[str] = []
    
    # Check 1: Verify critical templates loaded
    try:
        from src.common.templates import verify_templates, get_loaded_templates
        if not verify_templates():
            loaded = get_loaded_templates()
            failed = [name for name, status in loaded.items() if not status]
            errors.append(f"Failed to load templates: {', '.join(failed)}")
    except Exception as e:
        errors.append(f"Template system error: {e}")
    
    # Check 1b: the game sprites and screenshot templates legacy uses are the files the asset manifest pins
    try:
        from src.common.templates import asset_problems
        errors.extend(asset_problems())
    except Exception as e:
        errors.append(f"Asset registry error: {e}")

    # Check 2: Verify interception driver
    try:
        import interception

        # Test that the driver context initialized and devices are set
        if not interception.inputs._g_context.valid:
            errors.append("Interception driver context not valid")
        interception.inputs.get_keyboard()
        interception.inputs.get_mouse()
    except ImportError:
        errors.append("Interception module not installed")
    except Exception as e:
        errors.append(f"Interception error: {e}")
    
    # Check 3: Verify assets directory exists
    import os
    if not os.path.exists('assets'):
        errors.append("Assets directory not found")
    
    # Check 4: Verify local settings loaded
    try:
        from src.common.local_settings import local_settings
        local_settings.load()
    except Exception as e:
        errors.append(f"Settings loading error: {e}")

    return len(errors) == 0, errors


def print_startup_banner():
    """Print startup information."""
    print("\n" + "=" * 50)
    print("          Auto Maple - Starting Up")
    print("=" * 50)


def print_health_status(success: bool, errors: List[str]):
    """Print health check results."""
    if success:
        print("[✓] Health checks passed")
    else:
        print("[✗] Health checks failed:")
        for error in errors:
            print(f"    - {error}")
        print("\nSome features may not work correctly.")
        # Don't block on input - just continue after a brief pause
        # (console is hidden, so input() would block forever)
        time.sleep(2)


#############################
#       Main Startup        #
#############################
print_startup_banner()

# Ensure settings directory exists before any module initialization
ensure_settings_directory()

# Load local settings (auto-migrates from .env on first run)
from src.common.local_settings import local_settings
local_settings.load()

# Restore last active preset from disk (survives restarts)
from src.common import config as _cfg
_saved_preset = _cfg.load_saved_preset()
if _saved_preset is not None:
    _cfg.current_preset = _saved_preset
    print(f"[✓] Restored last preset: {_saved_preset}")

# Skip health checks at startup - they will run in background after GUI loads
# This ensures the GUI appears immediately for better UX

# Load security settings (auto login, credentials) into config now — the
# state machine (server_monitor) can reach BotState.LOGIN before GUI()
# constructs the Security panel, so this must happen before any module
# that reacts to state changes starts.
from src.gui.settings.security import preload_security_config
preload_security_config()

# Initialize modules
bot = Bot()
capture = Capture()
notifier = Notifier()
listener = Listener()

# Use adaptive polling during startup
poll_interval = timing.get('position_update')

print("\n[~] Starting modules...")

bot.start()
while not bot.ready:
    time.sleep(poll_interval)
print("[✓] Bot initialized")

# Start capture but don't wait for it (it needs MapleStory window)
capture.start()
print("[~] Capture starting (waiting for MapleStory window...)")

notifier.start()
while not notifier.ready:
    time.sleep(poll_interval)
print("[✓] Notifier initialized")

listener.start()
while not listener.ready:
    time.sleep(poll_interval)
print("[✓] Listener initialized")

# Ardent manager doesn't need a thread - bot calls it directly
from src.game import ardent
from src.common import config
config.ardent = ardent
print("[✓] Ardent manager initialized")

# Start read-only status server for remote observation
from src.modules.status_server import StatusServer
StatusServer().start()

# Start Server Status Monitor & Launcher
from src.modules.server_monitor import server_monitor
server_monitor.start()

# Start git-pull content updater (VM deployments; off by default)
from src.modules.updater import updater
updater.start()

print('\n[~] Successfully initialized Auto Maple')
print("=" * 50 + "\n")

# Start GUI - this will allow user to see status while capture waits for MapleStory
print("[~] Starting GUI...")
gui = GUI()

# Monitor capture ready status in background thread
def wait_for_capture():
    while not capture.ready:
        time.sleep(poll_interval)
    print("[✓] Capture initialized - MapleStory window found")

import threading
capture_thread = threading.Thread(target=wait_for_capture, daemon=True)
capture_thread.start()

# Run health checks in background after GUI is ready
def background_health_check():
    """Run health checks in background after GUI loads."""
    time.sleep(0.5)  # Let GUI fully initialize
    print("\n[~] Running health checks in background...")
    health_ok, health_errors = run_health_checks()
    if health_ok:
        print("[✓] Health checks passed")
    else:
        print("[✗] Health check issues:")
        for error in health_errors:
            print(f"    - {error}")

health_thread = threading.Thread(target=background_health_check, daemon=True)
health_thread.start()

# Load a preset's command book + routine so an unattended start (auto-login ->
# travel and start) has something to run; on the GUI thread, before mainloop.
gui.view.status.auto_load_preset()

gui.start()
