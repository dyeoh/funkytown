"""Input latency test: Esc -> MENU window, timed from the press to the first captured image showing it."""

import threading
import time
import types

import numpy as np
from src.common import config
from src.modules import input_latency as il

REACT_S = 0.12  # the fake game opens/closes the MENU this long after a press


def _fake_game(monkeypatch):
    shown = {'menu': False}
    cap = types.SimpleNamespace(window={'scale_x': 1.0, 'scale_y': 1.0}, image_time=None, frame=None)

    def publish():
        frame = np.full((768, 1366, 3), 200 if shown['menu'] else 20, np.uint8)
        cap.image_time = time.perf_counter()
        cap.frame = frame

    def on_press():
        time.sleep(REACT_S)
        shown['menu'] = not shown['menu']
        publish()

    monkeypatch.setattr(il, 'key_down', lambda key: threading.Thread(target=on_press).start())
    monkeypatch.setattr(il, 'key_up', lambda key: None)
    monkeypatch.setattr(il, 'GAP_S', (0.0, 0.01))
    monkeypatch.setattr(il, 'TRIALS', 3)
    monkeypatch.setattr(config, 'capture', cap, raising=False)
    publish()
    return shown


def test_measures_press_to_captured_reaction(monkeypatch):
    monkeypatch.setenv(il.BENCH_ENV, '1')
    monkeypatch.setattr(il, '_ran', False)
    shown = _fake_game(monkeypatch)
    lines = []
    assert il.run_once_if_requested(log=lines.append)
    result = lines[-1]
    assert 'n=6 misses=0' in result
    p50 = float(result.split('press->captured p50 ')[1].split(' ')[0])
    assert REACT_S * 1000 <= p50 < REACT_S * 1000 + 80
    assert shown['menu'] is False  # left closed
    assert not il.run_once_if_requested(log=lines.append)  # once per process


def test_off_without_the_env(monkeypatch):
    monkeypatch.delenv(il.BENCH_ENV, raising=False)
    monkeypatch.setattr(il, '_ran', False)
    assert not il.run_once_if_requested(log=lambda line: None)
