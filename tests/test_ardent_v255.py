"""v255 Ardentmill: close works in the ARDENT state, and return is Up at the Exit portal."""

import importlib

# src/game/__init__ may rebind `ardent` to the instance; fetch the module itself
ardent_mod = importlib.import_module('src.game.ardent')


def _record(monkeypatch):
    pressed = []
    monkeypatch.setattr(ardent_mod, 'operational_press', lambda key, *a, **k: pressed.append(key))
    monkeypatch.setattr(ardent_mod, 'release_all_keys', lambda: None)
    monkeypatch.setattr(ardent_mod, 'adaptive_sleep', lambda *_: None)
    return pressed


def test_close_presses_escape_outside_enabled(monkeypatch):
    pressed = _record(monkeypatch)
    ardent_mod.ardent._do_close()
    assert pressed == ['esc']


def test_return_closes_window_and_presses_up_only(monkeypatch):
    pressed = _record(monkeypatch)
    win = ardent_mod.ardent
    monkeypatch.setattr(win, 'ensure_closed', lambda: True)
    monkeypatch.setattr(win, '_minimap_snapshot', lambda: None)
    monkeypatch.setattr(win, '_wait_left_map', lambda *a, **k: True)
    monkeypatch.setattr(win, '_wait_for_menu_icon', lambda *a, **k: True)
    assert win.return_from_ardent() is True
    assert pressed == ['up']
    assert win.ardent_key not in pressed


def test_left_map_detects_a_different_minimap(monkeypatch):
    import numpy as np
    from src.common import config

    win = ardent_mod.ardent
    ardentmill = np.full((80, 180, 3), 200, np.uint8)
    night_road = np.full((80, 180, 3), 20, np.uint8)

    class FakeCapture:
        minimap = {'minimap': night_road}

    monkeypatch.setattr(config, 'capture', FakeCapture())
    assert win._wait_left_map(ardentmill, timeout=0.2) is True
    FakeCapture.minimap = {'minimap': ardentmill.copy()}
    assert win._wait_left_map(ardentmill, timeout=0.2) is False
