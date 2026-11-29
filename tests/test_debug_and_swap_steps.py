"""Debug screenshots (save, prune, safe serving) and swap steps that report failure with False."""

import importlib
import types

import numpy as np
from src.common import config, debug_shots


def test_save_list_and_resolve(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    monkeypatch.setattr(config, 'capture', types.SimpleNamespace(frame=np.zeros((10, 10, 3), np.uint8)), raising=False)
    path = debug_shots.save('cashshop', 'enter ui/missing')
    assert path and path.endswith('_enter_ui_missing.png')
    listing = debug_shots.listing()
    name = listing['debug/cashshop'][0]
    assert debug_shots.resolve(f'debug/cashshop/{name}') is not None


def test_resolve_refuses_traversal_and_other_files(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    for bad in ('../secrets.png', 'debug/../x.png', 'debug/cashshop/../../a.png', 'logs/x.png',
                'debug/cashshop/a.py', 'debug/cash shop/a.png', 'captcha/s/a.exe'):
        assert debug_shots.resolve(bad) is None, bad


def test_prune_keeps_the_newest(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    monkeypatch.setattr(debug_shots, 'KEEP', 3)
    frame = np.zeros((4, 4, 3), np.uint8)
    for i in range(5):
        debug_shots.save('x', f'n{i}', frame)
    assert len(debug_shots.listing()['debug/x']) == 3


def test_a_step_returning_false_stops_the_swap(monkeypatch):
    nm = importlib.import_module('src.modules.notifier')
    notifier = object.__new__(nm.Notifier)
    events = []
    notifier._alert = lambda kind, message='': events.append(('alert', message))
    notifier._recover_to_game = lambda label: events.append(('recover', label))
    assert notifier._safe_step(lambda: False, 'Store pets', 'MidnightSwap') is False
    assert events[0][0] == 'alert' and 'Store pets' in events[0][1]
    assert events[1] == ('recover', 'MidnightSwap')
    events.clear()
    assert notifier._safe_step(lambda: None, 'Swap to preset 1', 'MidnightSwap') is True
    assert notifier._safe_step(lambda: True, 'Retrieve pets', 'MidnightSwap') is True
    assert not events
