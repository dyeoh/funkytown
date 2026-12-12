"""Tests for LoginFlow's centralized interruption-dialog handling.

Covers the resilience refactor: unexpected dialogs (wrong password,
incorrect OTP, weak security popups) are now caught by one
priority-ordered checklist instead of being wedged into whichever step
function happened to be running when they could appear.
"""

import time

import pytest

from src.login.login_flow import LoginFatalError, login_flow


@pytest.fixture(autouse=True)
def _no_sleep(monkeypatch):
    """_await_game_load() polls with real time.sleep() calls;
    keep tests fast without changing the timeout/loop logic itself.

    Patches the real `time` module directly rather than importing
    src.login.login_flow "as" an alias — `import src.login.login_flow as X`
    resolves via attribute lookup on the `src.login` package, and
    src/login/__init__.py does `from .login_flow import login_flow`,
    which rebinds that package's `login_flow` attribute to the *instance*,
    shadowing the submodule. `X` would end up bound to the instance, not
    the module, and `X.time` would fail.
    """
    monkeypatch.setattr(time, 'sleep', lambda _s: None)


def _patch_handlers(monkeypatch, *, incorrect_otp=False, wrong_password=False,
                    weak_security_dialog=False, weak_security_first_password=False):
    """Stub every recognizer/handler pair _interruption_handlers() builds,
    without needing real screen capture — each recognizer returns a fixed
    bool, each handler just records that it ran.
    """
    calls = []

    # NOTE: `from src.login import login_otp` binds the *instance*, not the
    # submodule — src/login/__init__.py does `from .login_otp import
    # login_otp`, which rebinds the `login_otp` attribute on the `src.login`
    # package (shadowing the submodule of the same name). Same for
    # login_screen/character_select. See login_flow's own test suite notes
    # from earlier this session for the same gotcha.
    from src.login import character_select, login_otp, login_screen

    monkeypatch.setattr(login_otp, '_detect_incorrect_otp', lambda: incorrect_otp)
    monkeypatch.setattr(login_otp, '_dismiss_incorrect_otp',
                        lambda: calls.append('incorrect_otp'))

    monkeypatch.setattr(login_screen, 'detect_wrong_password', lambda: wrong_password)
    # the real dismiss presses Enter through the Interception driver (absent on CI)
    monkeypatch.setattr(login_screen, 'dismiss_wrong_password',
                        lambda: calls.append('wrong_password'))

    monkeypatch.setattr(character_select, 'detect_weak_security_dialog',
                        lambda: weak_security_dialog)
    monkeypatch.setattr(character_select, 'dismiss_weak_security_dialog',
                        lambda: calls.append('weak_security_dialog'))

    monkeypatch.setattr(login_screen, 'detect_weak_security_first_password',
                        lambda: weak_security_first_password)
    monkeypatch.setattr(login_screen, 'dismiss_weak_security_first_password',
                        lambda: calls.append('weak_security_first_password'))

    return calls


def test_no_interruption_present_returns_false(monkeypatch):
    _patch_handlers(monkeypatch)
    assert login_flow._check_for_interruptions() is False


def test_weak_security_dialog_is_detected_and_dismissed(monkeypatch):
    """This is exactly the popup that previously needed a bespoke wedge
    in _step_character_select() — now it's just a registry entry.
    """
    calls = _patch_handlers(monkeypatch, weak_security_dialog=True)

    handled = login_flow._check_for_interruptions()

    assert handled is True
    assert calls == ['weak_security_dialog']


def test_weak_security_first_password_is_detected_and_dismissed(monkeypatch):
    calls = _patch_handlers(monkeypatch, weak_security_first_password=True)

    handled = login_flow._check_for_interruptions()

    assert handled is True
    assert calls == ['weak_security_first_password']


def test_incorrect_otp_takes_priority_over_weak_security(monkeypatch):
    """Priority order matters: an innermost popup (incorrect OTP) sitting
    on top of a screen must be cleared before anything else, even if a
    lower-priority recognizer would also match this frame.
    """
    calls = _patch_handlers(monkeypatch, incorrect_otp=True, weak_security_dialog=True)

    handled = login_flow._check_for_interruptions()

    assert handled is True
    assert calls == ['incorrect_otp']


def test_wrong_password_raises_fatal_and_does_not_retry(monkeypatch):
    _patch_handlers(monkeypatch, wrong_password=True)

    with pytest.raises(LoginFatalError):
        login_flow._check_for_interruptions()


def test_await_game_load_clears_a_late_dialog_then_returns_once_in_world(monkeypatch):
    """Simulates the post-PIN-entry/game-load case: the dialog isn't
    present on the first poll, appears a tick later and is dismissed;
    the wait then returns as soon as the game world shows instead of
    sleeping out a fixed settle.
    """
    from src.game.game_menu import game_menu
    from src.login import character_select

    state = {'ticks': 0, 'dismissed': False}

    def flaky_detect():
        state['ticks'] += 1
        # Not present on tick 1, present on tick 2, gone once dismissed —
        # mirrors a real dialog rendering a moment late and then closing.
        return state['ticks'] >= 2 and not state['dismissed']

    dismissed = []

    def fake_dismiss():
        state['dismissed'] = True
        dismissed.append(True)

    _patch_handlers(monkeypatch)  # baseline: everything else off
    monkeypatch.setattr(character_select, 'detect_weak_security_dialog', flaky_detect)
    monkeypatch.setattr(character_select, 'dismiss_weak_security_dialog', fake_dismiss)
    monkeypatch.setattr(game_menu, 'is_in_game_world', lambda: state['dismissed'])

    assert login_flow._await_game_load(timeout=1.0) is True
    assert dismissed == [True]
