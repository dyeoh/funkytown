"""ChannelSelector: the v255 character creation guide is skipped before clicking Bootes."""

import importlib

from src.common.ui_interfaces import DetectionResult

# src.login re-exports the channel_selector *instance* under the module's name
cs = importlib.import_module('src.login.channel_selector')


def _selector(monkeypatch, found):
    presses = []
    selector = cs.ChannelSelector()
    monkeypatch.setattr(selector, 'detect_template', lambda *a, **kw: DetectionResult(found=found))
    monkeypatch.setattr(cs, 'operational_press', lambda key, *a, **kw: presses.append(key))
    monkeypatch.setattr(cs, 'adaptive_sleep', lambda *a, **kw: None)
    return selector, presses


def test_template_loaded():
    assert cs.SKIP_GUIDE_BUTTON is not None


def test_guide_shown_presses_esc(monkeypatch):
    selector, presses = _selector(monkeypatch, found=True)
    assert selector._skip_guide_if_shown()
    assert presses == ['esc']


def test_no_guide_no_keypress(monkeypatch):
    selector, presses = _selector(monkeypatch, found=False)
    assert not selector._skip_guide_if_shown()
    assert presses == []
