"""Popups: MENU and website panel closed by their X, notices confirmed, questions cancelled."""

import importlib

import numpy as np
from src.common.ui_interfaces import DetectionResult

lp = importlib.import_module('src.game.login_popups')

WINDOW = {'left': 100, 'top': 50, 'scale_x': 1.0, 'scale_y': 1.0}
AT = (900, 157)


class _Capture:
    window = WINDOW


def _popups(monkeypatch, on_screen):
    """on_screen: successive lists of visible templates (one list per round)."""
    actions = []
    rounds = iter(on_screen)
    state = {'visible': next(rounds)}
    popups = lp.LoginPopups()

    def visible(template):
        return any(template is t for t in state['visible'])

    def detect(template, **kw):
        return DetectionResult(found=True, position=AT) if visible(template) else DetectionResult(found=False)

    def advance(*a, **kw):
        state['visible'] = next(rounds, [])

    monkeypatch.setattr(popups, 'detect_template', detect)
    monkeypatch.setattr(lp.utils, 'multi_match', lambda frame, t, threshold: [AT] if visible(t) else [])
    monkeypatch.setattr(lp, 'operational_click', lambda target, **kw: actions.append(('click', target)))
    monkeypatch.setattr(lp, 'operational_press', lambda key, *a, **kw: actions.append(key))
    monkeypatch.setattr(lp, 'adaptive_sleep', advance)
    monkeypatch.setattr(lp.config, 'capture', _Capture(), raising=False)
    return popups, actions


def _screen(dx=0, dy=0):
    return ('click', (AT[0] + WINDOW['left'] + dx, AT[1] + WINDOW['top'] + dy))


def test_templates_loaded():
    for template in (lp.WEBSITE_HEADER, lp.OK_BUTTON, lp.CANCEL_BUTTON, lp.MENU_HEADER):
        assert template is not None


def test_website_then_notice(monkeypatch):
    popups, actions = _popups(monkeypatch, [[lp.WEBSITE_HEADER, lp.OK_BUTTON], [lp.OK_BUTTON], []])
    assert popups.dismiss_all() == 2
    assert actions == [_screen(*lp._WEBSITE_CLOSE_OFFSET), _screen()]


def test_question_popup_is_cancelled(monkeypatch):
    popups, actions = _popups(monkeypatch, [[lp.OK_BUTTON, lp.CANCEL_BUTTON], []])
    assert popups.dismiss_all() == 1
    assert actions == ['esc']


def test_nothing_shown(monkeypatch):
    popups, actions = _popups(monkeypatch, [[]])
    assert popups.dismiss_all() == 0
    assert actions == []


def test_blocking_menu_closed_by_x_not_esc(monkeypatch):
    popups, actions = _popups(monkeypatch, [[lp.MENU_HEADER, lp.OK_BUTTON]])
    frame = np.zeros((768, 1366, 3), np.uint8)
    assert popups.dismiss_blocking(frame) == 'menu'
    assert actions == [_screen(*lp._MENU_CLOSE_OFFSET)]


def test_blocking_notice_uses_given_frame(monkeypatch):
    popups, actions = _popups(monkeypatch, [[lp.OK_BUTTON]])
    monkeypatch.setattr(popups, 'detect_template', lambda *a, **kw: (_ for _ in ()).throw(AssertionError))
    assert popups.dismiss_blocking(np.zeros((768, 1366, 3), np.uint8)) == 'notice'
    assert actions == [_screen()]
