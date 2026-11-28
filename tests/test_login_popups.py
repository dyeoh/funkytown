"""LoginPopups: website panel closed by its X, notices confirmed, questions cancelled."""

import importlib

from src.common.ui_interfaces import DetectionResult

lp = importlib.import_module('src.game.login_popups')

WINDOW = {'left': 100, 'top': 50, 'scale_x': 1.0, 'scale_y': 1.0}


class _Capture:
    window = WINDOW


def _popups(monkeypatch, on_screen):
    """on_screen: list of successive lists of visible templates (one set per check round)."""
    actions = []
    rounds = iter(on_screen)
    state = {'visible': next(rounds)}
    popups = lp.LoginPopups()

    def detect(template, **kw):
        visible = state['visible']
        if any(template is t for t in visible):
            return DetectionResult(found=True, position=(900, 157))
        return DetectionResult(found=False)

    def advance(*a, **kw):
        state['visible'] = next(rounds, [])

    monkeypatch.setattr(popups, 'detect_template', detect)
    monkeypatch.setattr(popups, 'click_template', lambda t, **kw: actions.append('ok') or True)
    monkeypatch.setattr(lp, 'operational_click', lambda target, **kw: actions.append(('click', target)))
    monkeypatch.setattr(lp, 'operational_press', lambda key, *a, **kw: actions.append(key))
    monkeypatch.setattr(lp, 'adaptive_sleep', advance)
    monkeypatch.setattr(lp.config, 'capture', _Capture(), raising=False)
    return popups, actions


def test_templates_loaded():
    assert lp.WEBSITE_HEADER is not None
    assert lp.OK_BUTTON is not None
    assert lp.CANCEL_BUTTON is not None


def test_website_then_notice(monkeypatch):
    popups, actions = _popups(monkeypatch, [[lp.WEBSITE_HEADER, lp.OK_BUTTON], [lp.OK_BUTTON], []])
    assert popups.dismiss_all() == 2
    assert actions == [('click', (900 + 100 + lp._WEBSITE_CLOSE_DX, 157 + 50)), 'ok']


def test_question_popup_is_cancelled(monkeypatch):
    popups, actions = _popups(monkeypatch, [[lp.OK_BUTTON, lp.CANCEL_BUTTON], []])
    assert popups.dismiss_all() == 1
    assert actions == ['esc']


def test_nothing_shown(monkeypatch):
    popups, actions = _popups(monkeypatch, [[]])
    assert popups.dismiss_all() == 0
    assert actions == []
