"""Login and Ardent waits: react to what shows instead of sleeping fixed times."""

import sys
import time

import numpy as np
import pytest

from src.common import config
from src.common import ui_interfaces as ui
from src.login import login_screen


class _Capture:
    """A capture whose frame object changes every ``every`` reads (a new image)."""

    window = {'left': 0, 'top': 0, 'width': 1366, 'height': 768}

    def __init__(self, every=1):
        self._every, self._reads, self._frame = every, 0, np.zeros((4, 4, 3), np.uint8)

    @property
    def frame(self):
        self._reads += 1
        if self._reads % self._every == 0:
            self._frame = np.zeros((4, 4, 3), np.uint8)
        return self._frame


@pytest.fixture
def capture(monkeypatch):
    cap = _Capture()
    monkeypatch.setattr(config, 'capture', cap, raising=False)
    return cap


def test_route_handles_the_nag_before_the_otp_without_waiting_out_the_otp(monkeypatch):
    screen_module = sys.modules['src.login.login_screen']
    seen = {'nag': True, 'otp': False, 'login': True}
    calls = []

    def dismiss_nag():
        calls.append('nag')
        seen['nag'], seen['otp'] = False, True       # the OTP prompt shows once the nag is gone

    def handle_otp(secret=None):
        calls.append('otp')
        seen['otp'], seen['login'] = False, False    # OTP accepted -> past the login screen
        return True

    monkeypatch.setattr(login_screen, 'detect_wrong_password', lambda: False)
    monkeypatch.setattr(login_screen, 'detect_weak_security_first_password', lambda: seen['nag'])
    monkeypatch.setattr(login_screen, 'dismiss_weak_security_first_password', dismiss_nag)
    monkeypatch.setattr(login_screen, 'is_active', lambda use_cache=True: seen['login'])
    monkeypatch.setattr(screen_module.login_otp, 'is_open', lambda use_cache=True: seen['otp'])
    monkeypatch.setattr(screen_module.login_otp, 'handle_otp', handle_otp)

    started = time.perf_counter()
    assert login_screen._route_after_login('secret') is True
    assert calls == ['nag', 'otp']
    assert time.perf_counter() - started < 1.0       # the old order waited 10 s for the OTP first


def test_no_cursor_move_means_no_wait(monkeypatch, capture):
    import src.common.vkeys as vkeys
    monkeypatch.setattr(ui.CursorSafety, '_last_move_time', 0.0)
    monkeypatch.setattr(ui.CursorSafety, 'get_safe_position', staticmethod(lambda corner='top_left': (50, 50)))
    monkeypatch.setattr(vkeys, 'cursor_position', lambda: (50, 50))
    monkeypatch.setattr(vkeys, 'mouse_move_to', lambda x, y: pytest.fail('moved a parked cursor'))
    monkeypatch.setattr(ui, 'wait_fresh_frame', lambda *a, **k: pytest.fail('waited without a move'))
    assert ui.CursorSafety.move_cursor_safe() is False


def test_a_move_waits_for_the_next_image_only(monkeypatch, capture):
    import src.common.vkeys as vkeys
    moves = []
    monkeypatch.setattr(ui.CursorSafety, '_last_move_time', 0.0)
    monkeypatch.setattr(ui.CursorSafety, 'get_safe_position', staticmethod(lambda corner='top_left': (50, 50)))
    monkeypatch.setattr(vkeys, 'cursor_position', lambda: (700, 400))
    monkeypatch.setattr(vkeys, 'mouse_move_to', lambda x, y: moves.append((x, y)))
    capture._every = 3                                # a new image on the third read
    started = time.perf_counter()
    assert ui.CursorSafety.move_cursor_safe() is True
    assert moves == [(50, 50)] and time.perf_counter() - started < ui.FRESH_FRAME_MAX_S


def test_fresh_frame_wait_is_capped(capture):
    capture._every = 10 ** 9                          # the image never changes
    started = time.perf_counter()
    assert ui.wait_fresh_frame(max_s=0.05) is False
    assert time.perf_counter() - started < 0.2


def test_ardent_presses_its_key_once_when_the_window_shows(monkeypatch):
    import src.game.ardent  # noqa: F401  (registers the module in sys.modules)
    ardent_module = sys.modules["src.game.ardent"]
    Ardent = ardent_module.Ardent

    ardent = Ardent()
    presses = []
    state = {'open': False}
    monkeypatch.setattr(ardent, '_check_state', lambda: True)
    monkeypatch.setattr(ardent, 'is_open', lambda use_cache=True: state['open'])
    monkeypatch.setattr(ardent_module, 'release_all_keys', lambda: None)
    monkeypatch.setattr(ardent_module, 'adaptive_sleep', lambda *a, **k: None)

    def press(key, n=1, down_time=None, up_time=None):
        presses.append(key)
        state['open'] = True                          # the window renders after the press
    monkeypatch.setattr(ardent_module, 'operational_press', press)

    assert ardent.open(timeout=ardent_module.OPEN_WAIT_SEC * 2, max_attempts=2) is True
    assert presses == [ardent.ardent_key]


def test_ardent_never_presses_again_once_the_window_is_up(monkeypatch):
    import src.game.ardent  # noqa: F401
    ardent_module = sys.modules["src.game.ardent"]
    Ardent = ardent_module.Ardent

    ardent = Ardent()
    monkeypatch.setattr(ardent, 'is_open', lambda use_cache=True: True)
    monkeypatch.setattr(ardent_module, 'operational_press', lambda *a, **k: pytest.fail('toggled it closed'))
    assert ardent._do_open() is True


def test_route_does_not_end_on_a_one_poll_fade_before_the_otp(monkeypatch):
    screen_module = sys.modules['src.login.login_screen']
    polls = {'n': 0}
    calls = []

    def login_active(use_cache=True):
        polls['n'] += 1
        if polls['n'] == 1:
            return False                             # a fade: the login screen hidden for one poll
        return not calls                             # gone for good once the OTP was handled

    def otp_open(use_cache=True):
        return polls['n'] >= 1 and not calls          # the OTP prompt renders after the fade

    def handle_otp(secret=None):
        calls.append('otp')
        return True

    monkeypatch.setattr(login_screen, 'detect_wrong_password', lambda: False)
    monkeypatch.setattr(login_screen, 'detect_weak_security_first_password', lambda: False)
    monkeypatch.setattr(login_screen, 'is_active', login_active)
    monkeypatch.setattr(screen_module.login_otp, 'is_open', otp_open)
    monkeypatch.setattr(screen_module.login_otp, 'handle_otp', handle_otp)

    assert login_screen._route_after_login('secret') is True
    assert calls == ['otp']


def test_ui_speed_overrides_this_thread_only_and_restores():
    import threading

    from src.common import timing as timing_module
    t = timing_module.timing
    monkey = t._multiplier
    t._multiplier = 3.5
    try:
        seen = {}
        with timing_module.ui_speed(1.0):
            assert t.multiplier == 1.0 and abs(t.get('ui_transition') - 0.4) < 1e-9
            other = threading.Thread(target=lambda: seen.update(m=t.multiplier))
            other.start()
            other.join()
        assert seen['m'] == 3.5                       # the routine's thread keeps the profile
        assert t.multiplier == 3.5
    finally:
        t._multiplier = monkey
