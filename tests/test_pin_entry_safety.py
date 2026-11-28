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
        field = np.full((19, 186), 250, np.uint8)  # white input field
        for i in range(max(shown, 0)):
            x = 12 + 8 * i
            field[8:12, x:x + 4] = 110  # a '*'
        field[3:15, 14 + 8 * max(shown, 0)] = 20  # text cursor
        return field


@pytest.fixture
def keypad(monkeypatch):
    def make(**kw):
        pad = FakeKeypad(**kw)
        kb = pk.PinKeyboard()
        monkeypatch.setattr(kb, '_read_keypad', lambda: {})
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


# --- keypad labelling (in-game dialog) and the '*' counter -----------------

_TITLE = (431, 214)


def _synthetic_keypad(order, seed=0):
    """A frame with the in-game caps laid out on the v255 grid in ORDER ('' = decoy)."""
    import cv2

    rng = np.random.default_rng(seed)
    frame = np.full((768, 1366, 3), 205, np.uint8)
    blank = np.full((33, 37, 3), 236, np.uint8)
    for i, key in enumerate(order):
        row, col = divmod(i, pk._GRID_COLS)
        x = _TITLE[0] + pk._GRID_X0 + pk._GRID_PITCH * col + pk._CAP_INSET
        y = _TITLE[1] + pk._GRID_ROW_DY[row] + pk._CAP_INSET
        cap = cv2.cvtColor(pk.CAP_KEYS[key], cv2.COLOR_GRAY2BGR) if key else blank
        frame[y:y + 33, x:x + 37] = cap
    noise = rng.integers(-2, 3, frame.shape)  # capture noise
    return np.clip(frame.astype(np.int16) + noise, 0, 255).astype(np.uint8)


@pytest.mark.parametrize('seed', [0, 1, 2])
def test_keypad_labels_follow_shuffled_keys(seed):
    keys = list(pk.CAP_KEYS)
    rng = np.random.default_rng(seed)
    order = keys + [''] * (3 * pk._GRID_COLS - len(keys))  # 36 keys + decoys, 3 rows
    order = [order[i] for i in rng.permutation(len(order))]
    found = pk.read_keypad(_synthetic_keypad(order, seed), _TITLE)
    assert set(found) == set(keys)
    for i, key in enumerate(order):
        if not key:
            continue
        row, col = divmod(i, pk._GRID_COLS)
        cx = _TITLE[0] + pk._GRID_X0 + pk._GRID_PITCH * col + 20.5
        cy = _TITLE[1] + pk._GRID_ROW_DY[row] + 18.5
        assert abs(found[key][0] - cx) <= 1 and abs(found[key][1] - cy) <= 1, key


def test_star_counter_on_live_field_crops():
    import cv2

    base = 'tests/fixtures/pin_field/'
    assert pk.count_stars(cv2.imread(base + 'empty_cursor_on.png')) == 0
    assert pk.count_stars(cv2.imread(base + 'empty_cursor_off.png')) == 0
    assert pk.count_stars(cv2.imread(base + 'one_star.png')) == 1
