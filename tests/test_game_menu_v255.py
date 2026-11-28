"""v255 MENU: ESC toggles it and it fades in; open_and_click must not toggle it shut."""

import importlib

gm = importlib.import_module('src.game.game_menu')


class FakeMenu:
    """MENU that opens on ESC and shows its items only after FADE_POLLS more looks."""

    def __init__(self, fade_polls=3, has_item=True):
        self.open = False
        self.polls_since_open = 0
        self.fade_polls = fade_polls
        self.has_item = has_item
        self.esc = 0
        self.clicks = []

    def find(self, template, _threshold):
        if not self.open:
            return None
        self.polls_since_open += 1
        if template is gm.MENU_CHARACTER_HEADER:
            return (100, 100)
        if self.has_item and self.polls_since_open > self.fade_polls:
            return (300, 200)
        return None

    def press(self, key, *_a, **_k):
        assert key == 'esc'
        self.esc += 1
        self.open = not self.open
        self.polls_since_open = 0


def _wire(monkeypatch, menu):
    monkeypatch.setattr(gm.game_menu, '_check_state', lambda: True)
    monkeypatch.setattr(gm.game_menu, '_find', menu.find)
    monkeypatch.setattr(gm, 'operational_press', menu.press)
    monkeypatch.setattr(gm, 'operational_click', lambda pos, button='left': menu.clicks.append(pos))


def test_fading_menu_is_not_toggled_closed(monkeypatch):
    menu = FakeMenu(fade_polls=4)
    _wire(monkeypatch, menu)
    assert gm.game_menu.open_and_click(gm.MENU_EQUIP, label='Equip') is True
    assert menu.esc == 1
    assert menu.open is True
    assert menu.clicks == [(300, 200)]


def test_item_missing_from_open_menu_gives_up_without_toggling(monkeypatch):
    menu = FakeMenu(has_item=False)
    _wire(monkeypatch, menu)
    monkeypatch.setattr(gm, '_MENU_FADE_TIMEOUT', 0.05)
    assert gm.game_menu.open_and_click(gm.MENU_EQUIP, label='Equip') is False
    assert menu.esc == 1


def test_already_open_menu_needs_no_escape(monkeypatch):
    menu = FakeMenu(fade_polls=0)
    menu.open = True
    _wire(monkeypatch, menu)
    assert gm.game_menu.open_and_click(gm.MENU_CS, label='Cash Shop') is True
    assert menu.esc == 0
