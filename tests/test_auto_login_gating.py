"""Unit tests for the auto-login gating logic in src.modules.listener.

These exercise Listener._on_bot_state_change / preload_security_config
directly (no Tk, no screen capture, no real login flow) — see the module
docstring in listener.py for why this callback exists.
"""

import threading

import pytest

from src.common import config
from src.common.bot_state import BotState
from src.gui.settings.security import SecuritySettings, preload_security_config
from src.login.login_flow import login_flow
from src.modules.listener import Listener
from tests.conftest import wait_until


@pytest.fixture(autouse=True)
def reset_login_flow_state():
    """login_flow tracks its own running-thread state across calls to
    start(); reset it so one test's simulated in-progress login doesn't
    leak into the next.
    """
    login_flow._thread = None
    yield
    login_flow._thread = None


@pytest.fixture
def start_login_spy(monkeypatch):
    """Replace Listener.start_login with a spy that records invocation
    without touching winsound/screen-capture/real login flow.
    """
    called = threading.Event()
    monkeypatch.setattr(Listener, 'start_login', staticmethod(lambda: called.set()))
    return called


def test_login_state_does_not_trigger_autologin_when_disabled(
        state_manager, start_login_spy, monkeypatch):
    monkeypatch.setattr(config, 'enable_auto_login', False)

    Listener._on_bot_state_change(None, BotState.LOGIN)

    with pytest.raises(AssertionError):
        wait_until(start_login_spy.is_set, timeout=0.3,
                   message='start_login should not have fired')


def test_login_state_triggers_autologin_when_enabled(
        state_manager, start_login_spy, monkeypatch):
    monkeypatch.setattr(config, 'enable_auto_login', True)

    Listener._on_bot_state_change(None, BotState.LOGIN)

    wait_until(start_login_spy.is_set, timeout=2.0,
               message='start_login was never called')


@pytest.mark.parametrize('login_state', [
    BotState.LOGIN,
    BotState.LOGIN_CHANNEL_SELECT,
    BotState.LOGIN_CHARACTER_SELECT,
])
def test_any_login_family_state_triggers_autologin(
        state_manager, start_login_spy, monkeypatch, login_state):
    monkeypatch.setattr(config, 'enable_auto_login', True)

    Listener._on_bot_state_change(None, login_state)

    wait_until(start_login_spy.is_set, timeout=2.0,
               message=f'start_login was never called for {login_state}')


def test_non_login_state_never_triggers_autologin(
        state_manager, start_login_spy, monkeypatch):
    monkeypatch.setattr(config, 'enable_auto_login', True)

    Listener._on_bot_state_change(None, BotState.IDLE)

    with pytest.raises(AssertionError):
        wait_until(start_login_spy.is_set, timeout=0.3,
                   message='start_login should not fire for a non-login state')


def test_concurrent_login_transition_does_not_spawn_second_thread(
        state_manager, monkeypatch):
    """_on_bot_state_change's early-exit check (login_flow.is_running())
    should skip spawning another start_login() call while a login flow is
    already in progress — mirrors the old Listener._login_thread guard,
    now backed by the login_flow singleton instead.
    """
    call_count = {'n': 0}
    call_event = threading.Event()

    def fake_start_login():
        call_count['n'] += 1
        call_event.set()

    monkeypatch.setattr(config, 'enable_auto_login', True)
    monkeypatch.setattr(Listener, 'start_login', staticmethod(fake_start_login))

    # Simulate an already-running login flow.
    running_thread = threading.Thread(target=lambda: threading.Event().wait(1))
    running_thread.daemon = True
    running_thread.start()
    login_flow._thread = running_thread

    Listener._on_bot_state_change(None, BotState.LOGIN)

    with pytest.raises(AssertionError):
        wait_until(call_event.is_set, timeout=0.3,
                   message='start_login should not fire while login_flow is running')
    assert call_count['n'] == 0


def test_login_flow_start_only_runs_once_under_concurrent_callers():
    """The real duplicate-run guard: two callers racing to start a login
    at the same moment (e.g. the state-change auto-login trigger and
    notifier's disconnect-recovery handler, both spawning a thread that
    calls Listener.start_login for the same event) must still only ever
    result in one full_login() execution — this is the fix for the
    observed bug where credentials were typed twice.
    """
    import time

    run_count = {'n': 0}

    def fake_full_login(self):
        run_count['n'] += 1
        time.sleep(0.1)  # Keep the thread alive long enough to overlap
        return True

    # NOTE: `import src.login.login_flow as X` would bind X to the
    # `login_flow` *instance* here, not the module — src/login/__init__.py
    # does `from .login_flow import login_flow`, which rebinds the
    # `login_flow` attribute on the `src.login` package (shadowing the
    # submodule of the same name), and `import pkg.submodule as alias`
    # resolves via that package attribute. Import the class by name instead.
    from src.login.login_flow import LoginFlow
    orig_full_login = LoginFlow.full_login
    LoginFlow.full_login = fake_full_login
    try:
        results = []
        call_barrier = threading.Barrier(2, timeout=2)

        def caller():
            call_barrier.wait()  # Line both callers up to call start() together
            results.append(login_flow.start())

        threads = [threading.Thread(target=caller) for _ in range(2)]
        for t in threads:
            t.start()
        for t in threads:
            t.join(timeout=2)

        wait_until(lambda: run_count['n'] >= 1, timeout=2,
                   message='full_login() never ran')
        time.sleep(0.3)  # Let a wrongly-spawned second run start, if it would

        assert run_count['n'] == 1, (
            f'full_login() ran {run_count["n"]} times; expected exactly 1')
        assert sorted(results) == [False, True], (
            'exactly one caller should have started the flow, the other should get False')
    finally:
        LoginFlow.full_login = orig_full_login
        login_flow._thread = None


def test_preload_security_config_runs_before_gui(settings_dir, clean_security_config):
    """Regression test for the startup race: server_monitor can flip the
    state machine to LOGIN before GUI()/Security.__init__ ever runs, so
    config.enable_auto_login must be loadable from disk without
    constructing any Tk widgets.
    """
    saved = SecuritySettings('security')
    saved.set('enable_auto_login', True)
    saved.save_config()

    preload_security_config()

    assert config.enable_auto_login is True
