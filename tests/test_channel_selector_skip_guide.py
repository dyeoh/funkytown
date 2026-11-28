"""ChannelSelector on v255: guide is declined, world list is found, channel grid is 8 wide."""

import importlib

import numpy as np
import pytest
from src.common.ui_interfaces import DetectionResult

# src.login re-exports the channel_selector *instance* under the module's name
cs = importlib.import_module('src.login.channel_selector')


@pytest.mark.parametrize('name', ['SKIP_GUIDE_BUTTON', 'GUIDE_NEXT_BUTTON', 'GUIDE_DECLINE_BUTTON',
                                  'GUIDE_SKIP_CONFIRM_OK', 'BOOTES_WORLD_SELECTED'])
def test_templates_loaded(name):
    assert getattr(cs, name) is not None


def _selector(monkeypatch, guide_frames, steps_on_screen):
    """guide_frames: successive answers to "is the guide shown?"; steps: buttons that can be clicked."""
    clicked = []
    shown = iter(guide_frames)
    selector = cs.ChannelSelector()
    monkeypatch.setattr(selector, 'detect_template', lambda *a, **kw: DetectionResult(found=next(shown)))

    def click(template, **kw):
        if any(template is t for t in steps_on_screen):
            clicked.append(template)
            return True
        return False

    monkeypatch.setattr(selector, 'click_template', click)
    monkeypatch.setattr(cs, 'adaptive_sleep', lambda *a, **kw: None)
    return selector, clicked


def test_guide_declined_through_dialogs(monkeypatch):
    # shown at start, still shown after Next and I'm fine., gone after OK
    selector, clicked = _selector(monkeypatch, [True, True, True, False], [cs.GUIDE_NEXT_BUTTON])
    assert selector._skip_guide_if_shown()
    assert clicked == [cs.GUIDE_NEXT_BUTTON] * 3


def test_no_guide_no_clicks(monkeypatch):
    selector, clicked = _selector(monkeypatch, [False], [cs.GUIDE_NEXT_BUTTON])
    assert not selector._skip_guide_if_shown()
    assert clicked == []


def test_guide_without_known_button_gives_up(monkeypatch):
    selector, clicked = _selector(monkeypatch, [True], [])
    assert not selector._skip_guide_if_shown()
    assert clicked == []


def test_world_button_ignores_character_card(monkeypatch):
    frame = np.zeros((768, 1366), np.uint8)
    card, world_list = (99, 526), (1251, 144)
    monkeypatch.setattr(cs.utils, 'multi_match_scaled', lambda f, t, threshold: [card, world_list])
    matches = cs.ChannelSelector._world_button_matches(frame)
    assert card not in matches
    assert world_list in matches


def _cell(channel):
    idx = channel - 1
    x = 1366 * (cs._FIRST_CH_REL_X + (idx % cs._GRID_COLS) * cs._COL_STEP_REL)
    y = 768 * (cs._FIRST_CH_REL_Y + (idx // cs._GRID_COLS) * cs._ROW_STEP_REL)
    return round(x), round(y)


@pytest.mark.parametrize(('channel', 'expected'), [(1, (396, 318)), (8, (970, 318)), (9, (396, 352)),
                                                   (27, (560, 420))])
def test_channel_grid_v255_layout(channel, expected):
    assert _cell(channel) == expected
