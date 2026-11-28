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
    monkeypatch.setattr(win, 'wait_for_map_load', lambda *a, **k: True)
    assert win.return_from_ardent() is True
    assert pressed == ['up']
    assert win.ardent_key not in pressed
