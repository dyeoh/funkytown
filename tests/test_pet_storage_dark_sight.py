"""Pet storage with a hidden Shadower: cancel Dark Sight, answer the equipped-pet dialog.

Maple2, 2026-12-08: the Shadower reached town still in Dark Sight (Advanced
Dark Sight turns it on while attacking). The game ignored the pet unequip, the
cash shop then asked "...pet that you currently have equipped. Are you sure you
want to move it to the Cash Storage?", and the bot clicked "Move to Cash
Storage" under that dialog until it gave up.
"""

import importlib
from pathlib import Path

import cv2
import numpy as np
import pytest
from src.common import config, debug_shots, utils
from src.game import buff_bar

cs = importlib.import_module('src.game.cash_shop')

FIXTURES = Path(__file__).parent / 'fixtures' / 'pet_storage'
CLIENT_H, CLIENT_W = 768, 1366
WINDOW = {'left': 100, 'top': 50, 'width': CLIENT_W, 'height': CLIENT_H}
BAR_X = 930                       # where the buff bar strips were cut from the client
ICON_BOX = (981, 4, 1010, 33)     # Dark Sight icon in buff_bar_dark_sight.png, client px
SLOT_PX = 32
DIALOG_AT = (408, 240)            # where the dialog fixture was cut from the client
PANEL_AT = (16, 60)
OK_BOX = (520, 445, 679, 486)     # the dialog's OK button, client px
CANCEL_BOX = (689, 445, 848, 486)  # and its Cancel button


@pytest.fixture(autouse=True)
def fresh_gray_cache():
    """utils caches the last frame's grayscale; a test starts without one."""
    utils._gray_cache['last'] = (None, None)


@pytest.fixture(autouse=True)
def debug_pictures(tmp_path, monkeypatch):
    """The buff bar pictures a check keeps go to a throwaway folder."""
    monkeypatch.setattr(debug_shots, 'DEBUG_ROOT', str(tmp_path))
    return tmp_path / buff_bar.SHOT_CATEGORY


def _load(name):
    image = cv2.imread(str(FIXTURES / name))
    assert image is not None, name
    return image


def _client(image=None, at=(0, 0)):
    """A dark client frame with IMAGE pasted at AT (x, y)."""
    frame = np.full((CLIENT_H, CLIENT_W, 3), 24, np.uint8)
    if image is not None:
        x, y = at
        frame[y:y + image.shape[0], x:x + image.shape[1]] = image
    return frame


def _in_box(point, box):
    return box[0] <= point[0] <= box[2] and box[1] <= point[1] <= box[3]


class FakeCapture:
    def __init__(self, frame):
        self.frame = frame
        self.window = dict(WINDOW)


# --------------------------------------------------------------------------
# buff_bar.find
# --------------------------------------------------------------------------

def test_finds_dark_sight_in_the_buff_bar(monkeypatch):
    monkeypatch.setattr(config, 'capture', None)
    spot = buff_bar.find(buff_bar.DARK_SIGHT, _client(_load('buff_bar_dark_sight.png'), (BAR_X, 0)))
    assert spot is not None
    assert _in_box(spot, ICON_BOX)


def test_finds_dark_sight_with_another_stack_count(monkeypatch):
    monkeypatch.setattr(config, 'capture', None)
    strip = _load('buff_bar_dark_sight_count4.png')      # the other Shadower: count 4, not 5
    assert buff_bar.find(buff_bar.DARK_SIGHT, _client(strip, (900, 0))) is not None


def test_no_dark_sight_among_the_other_buffs(monkeypatch):
    monkeypatch.setattr(config, 'capture', None)
    assert buff_bar.find(buff_bar.DARK_SIGHT, _client(_load('buff_bar_plain.png'), (BAR_X, 0))) is None


def test_icon_below_the_buff_bar_is_not_a_buff(monkeypatch):
    monkeypatch.setattr(config, 'capture', None)
    frame = _client(_load('buff_bar_dark_sight.png'), (BAR_X, 400))
    assert buff_bar.find(buff_bar.DARK_SIGHT, frame) is None


def test_missing_template_is_never_found(monkeypatch):
    monkeypatch.setattr(config, 'capture', None)
    assert buff_bar.find(None, _client(_load('buff_bar_dark_sight.png'), (BAR_X, 0))) is None


# --------------------------------------------------------------------------
# buff_bar.cancel
# --------------------------------------------------------------------------

class FakeBuffBar:
    """A client whose Dark Sight icon goes when it is right-clicked on its slot."""

    def __init__(self, monkeypatch, hidden=True, cancellable=True, shift_on_first_aim=False,
                 cursor_covers_icon=False, ends_on_first_aim=False):
        self.hidden = hidden
        self.cancellable = cancellable
        self.shift_pending = shift_on_first_aim
        self.cursor_covers_icon = cursor_covers_icon    # a tooltip over the icon, cursor on the bar
        self.ends_pending = ends_on_first_aim           # the buff ends by itself as the cursor arrives
        self.waits = 0
        self.shift = 0
        self.cursor = None
        self.right_clicks = []
        self._on = _load('buff_bar_dark_sight.png')
        self._off = _load('buff_bar_plain.png')
        monkeypatch.setattr(config, 'capture', self)
        monkeypatch.setattr(buff_bar, 'mouse_move_to', self._move)
        monkeypatch.setattr(buff_bar, 'mouse_right_click', self._right_click)
        monkeypatch.setattr(buff_bar, 'AIM_SETTLE_S', 0)
        monkeypatch.setattr(buff_bar, 'GONE_POLL_S', 0.001)
        monkeypatch.setattr(buff_bar, 'GONE_TIMEOUT_S', 0.05)

    window = WINDOW

    @property
    def frame(self):
        on_bar = self.cursor is not None and self.cursor[1] < buff_bar.BAND_HEIGHT_REF
        covered = self.cursor_covers_icon and on_bar
        strip = self._on if self.hidden and not covered else self._off
        return _client(strip, (BAR_X - self.shift, 0))

    def icon_box(self):
        return tuple(v - self.shift if i % 2 == 0 else v for i, v in enumerate(ICON_BOX))

    def _move(self, x, y):
        self.cursor = (x - WINDOW['left'], y - WINDOW['top'])
        on_bar = self.cursor[1] < buff_bar.BAND_HEIGHT_REF
        if on_bar and self.shift_pending:
            self.shift_pending = False
            self.shift = SLOT_PX          # another buff ended: the bar re-packed
        if on_bar and self.ends_pending:
            self.ends_pending = False
            self.hidden = False           # Dark Sight ended by itself: another icon is in its slot now

    def _right_click(self, count=1):
        self.right_clicks.append(self.cursor)
        if self.cancellable and _in_box(self.cursor, self.icon_box()):
            self.hidden = False


def test_cancel_does_nothing_when_not_hidden(monkeypatch):
    game = FakeBuffBar(monkeypatch, hidden=False)
    assert buff_bar.cancel(buff_bar.DARK_SIGHT, 'Dark Sight') is True
    assert game.right_clicks == []
    assert game.cursor is None


def test_cancel_right_clicks_the_icon_once(monkeypatch):
    game = FakeBuffBar(monkeypatch)
    assert buff_bar.cancel(buff_bar.DARK_SIGHT, 'Dark Sight') is True
    assert len(game.right_clicks) == 1
    assert _in_box(game.right_clicks[0], ICON_BOX)
    assert game.cursor[1] > buff_bar.BAND_HEIGHT_REF      # parked off the bar afterwards


def test_cancel_does_not_click_a_slot_the_icon_has_left(monkeypatch):
    game = FakeBuffBar(monkeypatch, shift_on_first_aim=True)
    assert buff_bar.cancel(buff_bar.DARK_SIGHT, 'Dark Sight') is True
    assert len(game.right_clicks) == 1                      # none at the old slot
    assert _in_box(game.right_clicks[0], game.icon_box())
    assert not _in_box(game.right_clicks[0], ICON_BOX)


def test_an_icon_under_the_cursors_tooltip_is_still_clicked(monkeypatch):
    game = FakeBuffBar(monkeypatch, cursor_covers_icon=True)
    assert buff_bar.cancel(buff_bar.DARK_SIGHT, 'Dark Sight') is True
    assert len(game.right_clicks) == 1
    assert _in_box(game.right_clicks[0], ICON_BOX)


def test_a_buff_that_ends_by_itself_draws_no_click(monkeypatch):
    # the icon goes as the cursor arrives: whatever sits in its slot now must not be right-clicked
    game = FakeBuffBar(monkeypatch, ends_on_first_aim=True)
    assert buff_bar.cancel(buff_bar.DARK_SIGHT, 'Dark Sight') is True
    assert game.right_clicks == []


def test_no_wait_for_the_icon_to_go_when_nothing_was_clicked(monkeypatch):
    game = FakeBuffBar(monkeypatch, shift_on_first_aim=True)
    waits = []
    real_wait = buff_bar.wait_with_timeout
    monkeypatch.setattr(buff_bar, 'wait_with_timeout',
                        lambda *a, **k: waits.append(len(game.right_clicks)) or real_wait(*a, **k))
    assert buff_bar.cancel(buff_bar.DARK_SIGHT, 'Dark Sight') is True
    assert waits == [1]                                     # only after the one click that was made


def test_without_a_capture_nothing_is_found_or_clicked(monkeypatch):
    monkeypatch.setattr(config, 'capture', None)
    moves = []
    monkeypatch.setattr(buff_bar, 'mouse_move_to', lambda x, y: moves.append((x, y)))
    assert buff_bar.find(buff_bar.DARK_SIGHT) is None
    assert buff_bar._hover(buff_bar.DARK_SIGHT, (995, 18)) == buff_bar.MOVED
    assert moves == []


def test_cancel_gives_up_when_the_buff_stays(monkeypatch):
    game = FakeBuffBar(monkeypatch, cancellable=False)
    assert buff_bar.cancel(buff_bar.DARK_SIGHT, 'Dark Sight') is False
    assert len(game.right_clicks) == buff_bar.CANCEL_ATTEMPTS


# --------------------------------------------------------------------------
# buff_bar.report: what the check saw
# --------------------------------------------------------------------------

def _score(line):
    return float(line.split('best score ')[1].split(',')[0])


def test_a_check_that_sees_no_icon_says_so_with_its_score(monkeypatch, capsys, debug_pictures):
    FakeBuffBar(monkeypatch, hidden=False)
    assert buff_bar.cancel(buff_bar.DARK_SIGHT, 'Dark Sight') is True
    line = capsys.readouterr().out.strip()
    assert line.startswith('[BuffBar] Dark Sight is not in the buff bar (best score ')
    assert _score(line) < buff_bar.ICON_THRESHOLD
    pictures = list(debug_pictures.iterdir())
    assert len(pictures) == 1 and pictures[0].name.endswith('Dark_Sight_absent.png')
    assert cv2.imread(str(pictures[0])).shape[:2] == (buff_bar.BAND_HEIGHT_REF, CLIENT_W)


def test_a_check_that_sees_the_icon_says_so_with_its_score(monkeypatch, capsys, debug_pictures):
    FakeBuffBar(monkeypatch)
    assert buff_bar.cancel(buff_bar.DARK_SIGHT, 'Dark Sight') is True
    first = capsys.readouterr().out.splitlines()[0]
    assert first.startswith('[BuffBar] Dark Sight is in the buff bar (best score ')
    assert _score(first) >= buff_bar.ICON_THRESHOLD
    assert [p.name.split('_', 2)[2] for p in debug_pictures.iterdir()] == ['Dark_Sight_active.png']


def test_a_missing_template_is_reported_not_passed_silently(monkeypatch, capsys, debug_pictures):
    FakeBuffBar(monkeypatch)
    assert buff_bar.cancel(None, 'Dark Sight') is True
    assert 'Dark Sight icon template is not loaded' in capsys.readouterr().out
    assert not debug_pictures.exists()


def test_a_check_without_a_frame_is_reported(monkeypatch, capsys):
    monkeypatch.setattr(config, 'capture', None)
    assert buff_bar.cancel(buff_bar.DARK_SIGHT, 'Dark Sight') is True
    assert 'No frame to look for Dark Sight in' in capsys.readouterr().out


def test_the_dark_sight_template_is_loaded():
    assert buff_bar.DARK_SIGHT is not None


# --------------------------------------------------------------------------
# cash shop: the equipped-pet dialog
# --------------------------------------------------------------------------

@pytest.fixture
def shop(monkeypatch):
    """The cash shop controller with the cursor, the clock and the mouse faked."""
    monkeypatch.setattr(cs.CursorSafety, 'move_cursor_safe', lambda *a, **k: None)
    monkeypatch.setattr(cs, 'adaptive_sleep', lambda *a, **k: None)
    monkeypatch.setattr(cs, '_SERVER_DELAY', 0.001)
    monkeypatch.setattr(cs, '_DIALOG_GONE_TIMEOUT', 0.05)
    return cs.cash_shop


def _dialog_frame():
    return _client(_load('equipped_pet_dialog.png'), DIALOG_AT)


def test_decline_clicks_cancel_in_the_equipped_pet_dialog(shop, monkeypatch):
    # storing pets that are still equipped keeps the shop from being left: the move is declined
    capture = FakeCapture(_dialog_frame())
    monkeypatch.setattr(config, 'capture', capture)
    clicks = []

    def click(pos, **_kwargs):
        clicks.append((pos[0] - WINDOW['left'], pos[1] - WINDOW['top']))
        capture.frame = _client()          # Cancel closes the dialog
        return True

    monkeypatch.setattr(cs, 'verified_interception_click', click)
    assert shop._decline_equipped_pets() is True
    assert len(clicks) == 1
    assert _in_box(clicks[0], CANCEL_BOX)
    assert not _in_box(clicks[0], OK_BOX)


def test_the_equipped_pet_dialog_leaves_a_picture(shop, monkeypatch, tmp_path):
    # the unequip before it did not work; the picture is the only record of why
    monkeypatch.setattr(config, 'capture', FakeCapture(_dialog_frame()))
    monkeypatch.setattr(cs, 'verified_interception_click', lambda pos, **_kwargs: False)
    shop._decline_equipped_pets()
    names = [p.name.split('_', 2)[2] for p in (tmp_path / 'cashshop').iterdir()]
    assert names == ['equipped_pet_dialog.png']


def test_decline_reports_a_dialog_that_stays_open(shop, monkeypatch):
    monkeypatch.setattr(config, 'capture', FakeCapture(_dialog_frame()))
    monkeypatch.setattr(cs, 'verified_interception_click', lambda pos, **_kwargs: False)
    assert shop._decline_equipped_pets() is False


def test_no_decline_without_the_dialog(shop, monkeypatch):
    frame = _client(_load('cash_storage_panel.png'), PANEL_AT)
    monkeypatch.setattr(config, 'capture', FakeCapture(frame))
    clicks = []
    monkeypatch.setattr(cs, 'verified_interception_click', lambda pos, **_kwargs: clicks.append(pos))
    assert shop._decline_equipped_pets() is None
    assert clicks == []


def _move_clicks(shop, monkeypatch, registered, dialog):
    """Run _click_move_to_storage with a faked click result and dialog answer."""
    clicks = []

    def click(pos, **kwargs):
        assert kwargs.get('max_attempts') == 1     # never a blind retry under the dialog
        clicks.append(pos)
        return registered

    monkeypatch.setattr(cs, 'verified_interception_click', click)
    monkeypatch.setattr(shop, '_decline_equipped_pets', lambda: dialog)
    return shop._click_move_to_storage((300, 500)), clicks


def test_move_click_that_registers_needs_no_dialog(shop, monkeypatch):
    done, clicks = _move_clicks(shop, monkeypatch, registered=True, dialog=None)
    assert done is True
    assert len(clicks) == 1


def test_move_click_declines_the_dialog_instead_of_clicking_again(shop, monkeypatch):
    done, clicks = _move_clicks(shop, monkeypatch, registered=False, dialog=True)
    assert done == cs.PETS_EQUIPPED
    assert len(clicks) == 1


def test_a_dialog_that_came_late_is_answered_before_another_click(shop, monkeypatch):
    clicks, answers = [], iter([None, True])        # not there after the click, there before the next one
    monkeypatch.setattr(cs, 'verified_interception_click', lambda pos, **k: clicks.append(pos) or False)
    monkeypatch.setattr(shop, '_decline_equipped_pets', lambda: next(answers))
    assert shop._click_move_to_storage((300, 500)) == cs.PETS_EQUIPPED
    assert len(clicks) == 1


def test_a_dialog_that_will_not_close_fails_the_move(shop, monkeypatch):
    done, clicks = _move_clicks(shop, monkeypatch, registered=False, dialog=False)
    assert done is False
    assert len(clicks) == 1


def test_move_click_fails_after_its_attempts(shop, monkeypatch):
    done, clicks = _move_clicks(shop, monkeypatch, registered=False, dialog=None)
    assert done is False
    assert len(clicks) == cs._MOVE_CLICK_ATTEMPTS


def test_dark_sight_is_cancelled_before_the_unequip(shop, monkeypatch):
    steps = []
    monkeypatch.setattr(shop, '_check_state', lambda: True)
    monkeypatch.setattr(shop, '_close_leftover_windows', lambda: steps.append('close windows') or True)
    monkeypatch.setattr(cs.buff_bar, 'cancel',
                        lambda template, label: steps.append(f'cancel {label}') or True)
    monkeypatch.setattr(shop, '_unequip_pets', lambda: steps.append('unequip'))
    monkeypatch.setattr(shop, '_enter_cash_shop', lambda: False)
    monkeypatch.setattr(shop, '_abort', lambda reason: steps.append('abort'))
    assert shop.store_pets() is False
    assert steps == ['close windows', 'cancel Dark Sight', 'unequip', 'abort']
