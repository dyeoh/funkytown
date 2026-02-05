"""The central program that ties all the modules together."""

# Release trigger for pipeline
import os
import sys
import time
import ctypes
from typing import List, Tuple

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
    
    # Check 2: Verify interception driver
    try:
        import interception
        from src.common.vkeys import devices_configured
        # Test that we can get keyboard/mouse devices
        if interception.inputs.keyboard is None:
            errors.append("Interception keyboard device not found")
        if interception.inputs.mouse is None:
            errors.append("Interception mouse device not found")
        if not devices_configured:
            # Not a fatal error - just a warning
            print("[!] Device IDs not configured - using defaults")
            print("[!] Configure in Settings > Device Settings or set KDEVICE/MDEVICE in .env")
    except ImportError:
        errors.append("Interception module not installed")
    except Exception as e:
        errors.append(f"Interception error: {e}")
    
    # Check 3: Verify assets directory exists
    import os
    if not os.path.exists('assets'):
        errors.append("Assets directory not found")
    
    # Check 4: Verify environment loaded
    try:
        from dotenv import load_dotenv
        load_dotenv()
    except Exception as e:
        errors.append(f"Environment loading error: {e}")
    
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

# Skip health checks at startup - they will run in background after GUI loads
# This ensures the GUI appears immediately for better UX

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
from src.gui.windows import ardent_window
from src.common import config
config.ardent = ardent_window
print("[✓] Ardent manager initialized")

print('\n[~] Successfully initialized Auto Maple')
print(f'[~] Performance profile: {timing.profile.value} (multiplier: {timing.multiplier:.2f})')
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

# Check if device configuration is needed and show popup
def check_device_configuration():
    """Show device configuration popup if devices aren't configured."""
    time.sleep(0.3)  # Let GUI initialize first
    from src.common.vkeys import devices_configured
    if not devices_configured:
        # Devices not configured - show popup after a brief delay
        gui.root.after(100, lambda: show_device_setup_popup(gui.root))

def show_device_setup_popup(root):
    """Show a popup dialog for device configuration."""
    from src.gui.settings.devices import DeviceSetupDialog
    dialog = DeviceSetupDialog(root)

device_check_thread = threading.Thread(target=check_device_configuration, daemon=True)
device_check_thread.start()

gui.start()
