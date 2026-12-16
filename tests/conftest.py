"""Shared fixtures for the state-machine / auto-login test suite."""

import time

import pytest

from src.common import config
from src.common.bot_state import BotState, BotStateManager
from src.common.interfaces import Configurable


@pytest.fixture
def state_manager(monkeypatch):
    """A fresh BotStateManager wired into config.state_manager.

    Each test gets its own instance so listener registrations and state
    history from one test never leak into another.
    """
    manager = BotStateManager()
    monkeypatch.setattr(config, 'state_manager', manager)
    return manager


@pytest.fixture
def settings_dir(tmp_path, monkeypatch):
    """Redirect Configurable-backed settings (e.g. SecuritySettings) to a
    throwaway directory so tests never read/write the real .settings/security
    file.
    """
    monkeypatch.setattr(Configurable, 'DIRECTORY', str(tmp_path))
    return tmp_path


@pytest.fixture
def clean_security_config(monkeypatch):
    """Snapshot/restore the config.* attributes preload_security_config()
    (and the Security GUI panel) write to, so a test that populates them
    from disk never bleeds its values into the next test.
    """
    for attr in ('login_username', 'login_password', 'login_username_saved',
                 'enable_auto_login', 'pin', 'otp_secret'):
        monkeypatch.setattr(config, attr, getattr(config, attr))


@pytest.fixture
def on_farming_map(monkeypatch):
    """The screen shows the farming map: a start that looks where the character is goes ahead."""
    from src.game import location
    monkeypatch.setattr(location, 'where', lambda *a, **kw: location.Location.AWAY)


def wait_until(predicate, timeout=2.0, interval=0.01, message='condition not met in time'):
    """Poll predicate() until it returns truthy, or fail with an assertion.

    Used instead of a fixed time.sleep() so tests don't hardcode how long a
    background thread "should" take — they wait exactly as long as needed
    and fail fast with a clear message otherwise.
    """
    deadline = time.time() + timeout
    while time.time() < deadline:
        if predicate():
            return
        time.sleep(interval)
    raise AssertionError(message)
