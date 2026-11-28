"""2nd-password entry must never guess: one click per character, cancel when unsure.

A wrong 2nd password counts toward the account lockout; a cancelled dialog
costs nothing. These tests pin that policy down without any real PIN.
"""

import importlib

import numpy as np
import pytest

pk = importlib.import_module('src.common.pin_keyboard')
gp = importlib.import_module('src.game.game_pin')

PIN = '5370'  # test value only


class FakeKeypad:
    """Input field that shows one dot per registered click (optionally late or never)."""

    def __init__(self, registers=True, late=False):
        self.registers = registers
        self.late = late
        self.dots = 0
        self.clicks = 0
        self.reads = 0

    def click(self, _pos):
        self.clicks += 1
        if self.registers:
            self.dots += 1
        self.reads = 0

    def roi(self):
        self.reads += 1
        shown = self.dots if not (self.late and self.reads == 1) else self.dots - 1
        return np.full((10, 40), max(shown, 0) * 40, np.int64)


@pytest.fixture
def keypad(monkeypatch):
    def make(**kw):
        pad = FakeKeypad(**kw)
        kb = pk.PinKeyboard()
        monkeypatch.setattr(kb, '_find_key', lambda _t: (100, 100))
        monkeypatch.setattr(kb, '_click_at', pad.click)
        monkeypatch.setattr(kb, '_get_input_roi', pad.roi)
        monkeypatch.setattr(pk, 'adaptive_sleep', lambda *_: None)
        monkeypatch.setattr(pk.CursorSafety, 'move_cursor_safe', staticmethod(lambda *a, **k: None))
        for d in '0123456789':
            monkeypatch.setitem(pk.DIGIT_KEYS, d, np.zeros((5, 5), np.uint8))
        return kb, pad
    return make


def test_clean_entry_is_one_click_per_char(keypad):
    kb, pad = keypad()
    assert kb.enter_pin(PIN, header_pos=(0, 0)) is True
    assert pad.clicks == len(PIN)


def test_slow_field_is_waited_for_not_reclicked(keypad):
    kb, pad = keypad(late=True)
    assert kb.enter_pin(PIN, header_pos=(0, 0)) is True
    assert pad.clicks == len(PIN)


def test_unconfirmed_click_abandons_without_reclicking(keypad):
    kb, pad = keypad(registers=False)
    assert kb.enter_pin(PIN, header_pos=(0, 0)) is False
    assert pad.clicks == 1


def test_logs_never_contain_pin_characters(keypad, capsys):
    kb, _pad = keypad(registers=False)
    kb.enter_pin(PIN, header_pos=(0, 0))
    out = capsys.readouterr().out
    for line in out.splitlines():
        assert not any(f"'{c}'" in line for c in PIN), line


def _game_pin(monkeypatch, keyboard_ok=True, rejected=False):
    pressed = []
    monkeypatch.setattr(gp.game_pin, 'wait_until_open', lambda timeout=0: True)
    monkeypatch.setattr(gp.game_pin, '_find_header_position', lambda: (0, 0))
    monkeypatch.setattr(gp.pin_keyboard, 'enter_pin', lambda pin, pos: keyboard_ok)
    monkeypatch.setattr(gp.game_pin, '_wait_rejected', lambda timeout: rejected)
    monkeypatch.setattr(gp, 'operational_press', lambda key, *a, **k: pressed.append(key))
    monkeypatch.setattr(gp, 'adaptive_sleep', lambda *_: None)
    return pressed


def test_failed_keyboard_entry_cancels_and_never_submits(monkeypatch):
    pressed = _game_pin(monkeypatch, keyboard_ok=False)
    assert gp.game_pin.enter_pin(PIN) is False
    assert 'enter' not in pressed
    assert pressed == ['escape']


def test_rejected_pin_is_a_failure_and_not_resubmitted(monkeypatch):
    pressed = _game_pin(monkeypatch, rejected=True)
    assert gp.game_pin.enter_pin(PIN) is False
    assert pressed == ['enter', 'enter']  # submit once, then dismiss the notice


def test_accepted_pin_succeeds(monkeypatch):
    pressed = _game_pin(monkeypatch)
    assert gp.game_pin.enter_pin(PIN) is True
    assert pressed == ['enter']


def test_rejected_pin_sets_flag_cancel_does_not(monkeypatch):
    _game_pin(monkeypatch, rejected=True)
    gp.game_pin.enter_pin(PIN)
    assert gp.game_pin.last_rejected is True
    _game_pin(monkeypatch, keyboard_ok=False)
    gp.game_pin.enter_pin(PIN)
    assert gp.game_pin.last_rejected is False
