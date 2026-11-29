"""Integration tests for the two bot-launch flows against the real
ServerMonitor._run() state machine loop (src/modules/server_monitor.py),
mocking only the Win32/network boundary (launcher_screen, subprocess,
maplestatus.info).

Flow 1: MapleStory is not running when the bot starts.
Flow 2: MapleStory is already open, sitting at the login screen.
"""

import threading
import types

import pytest

from src.common import config
from src.common.bot_state import BotState
from src.login.launcher_screen import launcher_screen
from src.modules.server_monitor import ServerMonitor
from tests.conftest import wait_until


@pytest.fixture
def monitor(monkeypatch):
    """A ServerMonitor with the startup grace / poll intervals collapsed
    to near-zero so tests don't wait on the real 5s/60s production timing.
    """
    import src.modules.server_monitor as server_monitor_module
    monkeypatch.setattr(server_monitor_module.time, 'sleep', lambda _seconds: None)
    monkeypatch.setattr(launcher_screen, 'find_client_error_dialog', lambda: None)

    m = ServerMonitor(check_interval_sec=0, patch_poll_interval_sec=0)
    m.running = True
    thread = threading.Thread(target=m._run, daemon=True)

    yield m, thread

    m.running = False
    thread.join(timeout=2)


def test_maplestory_closed_launches_client(monitor, state_manager, monkeypatch):
    """Flow 1: client not running -> bot detects it's closed, confirms the
    server is online, and launches it.
    """
    monitor_obj, thread = monitor

    monkeypatch.setattr(launcher_screen, 'is_client_window_open', lambda: False)
    monkeypatch.setattr(launcher_screen, 'is_patching', lambda: False)
    monkeypatch.setattr(ServerMonitor, 'check_sea_online', lambda self: True)

    launched = threading.Event()

    def fake_launch_game(self):
        launched.set()
        config.state_manager.set_state(BotState.LAUNCHING)
        return True

    monkeypatch.setattr(ServerMonitor, 'launch_game', fake_launch_game)

    thread.start()

    wait_until(launched.is_set, message='launch_game() was never called')
    wait_until(lambda: state_manager.state == BotState.LAUNCHING,
               message='state never reached LAUNCHING')
    assert state_manager.state == BotState.LAUNCHING


def test_maplestory_open_at_login_screen_detected(monitor, state_manager, monkeypatch):
    """Flow 2: client already open and sitting at the login screen ->
    bot should progress CLIENT_LAUNCHED -> LOGIN without trying to launch
    anything.
    """
    monitor_obj, thread = monitor

    monkeypatch.setattr(launcher_screen, 'is_client_window_open', lambda: True)
    monkeypatch.setattr(launcher_screen, 'detect_login_phase', lambda: BotState.LOGIN)
    monkeypatch.setattr(config, 'capture', types.SimpleNamespace(ready=False))

    thread.start()

    wait_until(lambda: state_manager.state == BotState.LOGIN,
               message='state never reached LOGIN')
    assert state_manager.state == BotState.LOGIN


def test_maplestory_already_in_game_skips_login(monitor, state_manager, monkeypatch):
    """A client that was already running and already past login (capture
    calibrated) before the bot started should go straight to IDLE, not
    get routed through the login flow.
    """
    monitor_obj, thread = monitor

    monkeypatch.setattr(launcher_screen, 'is_client_window_open', lambda: True)
    # No login-flow screen is showing (already past login) -> capture.ready
    # fallback is what should route this to IDLE.
    monkeypatch.setattr(launcher_screen, 'detect_login_phase', lambda: None)
    monkeypatch.setattr(config, 'capture', types.SimpleNamespace(ready=True))
    # _client_launched_by_us defaults to False, matching "we didn't spawn it".

    thread.start()

    wait_until(lambda: state_manager.state == BotState.IDLE,
               message='state never reached IDLE')
    assert state_manager.state == BotState.IDLE


def test_login_screen_detection_wins_over_stale_capture_ready(monitor, state_manager, monkeypatch):
    """Regression test: a client that's genuinely sitting at a fresh login
    screen must be detected as LOGIN even if config.capture.ready is (or
    becomes) True — capture has been observed to mis-calibrate against
    login-screen UI elements, which previously caused CLIENT_CLOSED to
    jump straight to IDLE and skip the login screen entirely.
    """
    monitor_obj, thread = monitor

    monkeypatch.setattr(launcher_screen, 'is_client_window_open', lambda: True)
    monkeypatch.setattr(launcher_screen, 'detect_login_phase', lambda: BotState.LOGIN)
    # capture.ready is (falsely) True from the very first tick.
    monkeypatch.setattr(config, 'capture', types.SimpleNamespace(ready=True))

    thread.start()

    wait_until(lambda: state_manager.state == BotState.LOGIN,
               message='state never reached LOGIN (fell through to IDLE instead)')
    assert state_manager.state == BotState.LOGIN


def test_autologin_fires_on_first_login_detection_when_preloaded(
        monitor, state_manager, monkeypatch, settings_dir, clean_security_config):
    """Regression test tying the state machine to the auto-login fix:
    once config.enable_auto_login is preloaded (as main.py now does before
    starting server_monitor), the very first LOGIN detection for an
    already-open client should trigger auto-login — this is the exact
    race flow 2 exposed before the fix.
    """
    from src.gui.settings.security import SecuritySettings, preload_security_config
    from src.login.login_flow import login_flow
    from src.modules.listener import Listener

    saved = SecuritySettings('security')
    saved.set('enable_auto_login', True)
    saved.save_config()
    preload_security_config()
    assert config.enable_auto_login is True

    login_flow._thread = None
    fired = threading.Event()
    monkeypatch.setattr(Listener, 'start_login', staticmethod(lambda: fired.set()))
    state_manager.add_listener(lambda new_state: Listener._on_bot_state_change(None, new_state))

    monitor_obj, thread = monitor
    monkeypatch.setattr(launcher_screen, 'is_client_window_open', lambda: True)
    monkeypatch.setattr(launcher_screen, 'detect_login_phase', lambda: BotState.LOGIN)
    monkeypatch.setattr(config, 'capture', types.SimpleNamespace(ready=False))

    thread.start()

    wait_until(fired.is_set, message='auto-login never fired on first LOGIN detection')

    login_flow._thread = None


def test_client_closing_before_login_is_relaunched(monitor, state_manager, monkeypatch):
    """Regression: a client launched by us that closes while still on a
    pre-login screen used to stay CLIENT_CLOSED forever, because the launch
    left _last_state_online=True and the pre-login branch never cleared it.
    """
    monitor_obj, thread = monitor
    monitor_obj._last_state_online = True  # as left by the earlier launch_game()
    state_manager.set_state(BotState.CLIENT_LAUNCHED)

    monkeypatch.setattr(launcher_screen, 'is_client_window_open', lambda: False)
    monkeypatch.setattr(launcher_screen, 'is_patching', lambda: False)
    monkeypatch.setattr(ServerMonitor, 'check_sea_online', lambda self: True)

    launched = threading.Event()

    def fake_launch_game(self):
        launched.set()
        config.state_manager.set_state(BotState.LAUNCHING)
        return True

    monkeypatch.setattr(ServerMonitor, 'launch_game', fake_launch_game)
    thread.start()

    wait_until(launched.is_set, message='client was not relaunched after closing before login')
