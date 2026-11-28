"""Lie Detector captcha panel detection (v255, recorded on Maple2 2026-11-29)."""

import importlib
from pathlib import Path

import cv2
import numpy as np
import pytest
from src.common import templates
from src.detection.lie_detector import CaptchaDetector, panel_score

FIX = Path(__file__).parent / 'fixtures'
PANEL_ORIGIN = (380, 290)  # where the 300x260 panel crops sit on the 1366x768 client


def _frame(crop_path=None, origin=PANEL_ORIGIN, seed=0):
    rng = np.random.default_rng(seed)
    frame = rng.integers(0, 120, (768, 1366, 3), dtype=np.uint8)  # busy scene
    if crop_path is not None:
        crop = cv2.imread(str(crop_path))
        x, y = origin
        frame[y:y + crop.shape[0], x:x + crop.shape[1]] = crop
    return frame


@pytest.mark.parametrize('name', ['panel_58s.jpg', 'panel_10s.jpg'])
def test_panel_is_found(name):
    score, loc = panel_score(_frame(FIX / 'lie_detector' / name), templates.LIE_DETECTOR_YELLOW)
    assert score >= 0.9
    assert loc is not None


@pytest.mark.parametrize('name', ['h2.jpg', 'h3.jpg', 'h31.jpg', 'h35.jpg'])
def test_ordinary_frames_stay_low(name):
    frame = _frame(FIX / 'meso_cap' / name, origin=(1066, 380))
    score, _loc = panel_score(frame, templates.LIE_DETECTOR_YELLOW)
    assert score < 0.5


def test_detector_confirms_then_fires_once_per_sighting():
    detector = CaptchaDetector(templates.LIE_DETECTOR_YELLOW)
    panel = _frame(FIX / 'lie_detector' / 'panel_58s.jpg')
    empty = _frame()
    assert [detector.update(f) for f in (panel, panel, panel)] == [False, True, False]
    assert detector.update(empty) is False
    assert [detector.update(f) for f in (panel, panel)] == [False, True]


def test_notifier_stops_and_alerts(monkeypatch):
    notifier_mod = importlib.import_module('src.modules.notifier')
    calls = []
    fake = notifier_mod.Notifier.__new__(notifier_mod.Notifier)
    fake._frame_counter = 3
    fake._captcha_detector = CaptchaDetector(templates.LIE_DETECTOR_YELLOW, confirm=1)
    monkeypatch.setattr(notifier_mod, 'release_all_keys', lambda: calls.append('release'))
    monkeypatch.setattr(notifier_mod.config.state_manager, 'set_state', lambda s: calls.append(s.value))
    monkeypatch.setattr(fake, '_save_captcha_frame', lambda f: calls.append('saved'), raising=False)
    monkeypatch.setattr(fake, '_alert', lambda name, **k: calls.append(name), raising=False)
    assert fake._handle_lie_detector(_frame(FIX / 'lie_detector' / 'panel_58s.jpg')) is True
    assert calls == ['Idle', 'release', 'saved', 'siren']
