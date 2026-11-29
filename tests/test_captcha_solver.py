"""Lie Detector captcha: strip reading, pass notice, notifier flow."""

import importlib
from pathlib import Path

import cv2
import numpy as np
import pytest
from src.detection import captcha_solver as cs
from src.detection.lie_detector import CaptchaDetector
from src.game.lie_detector import _find_passed_ok

FIX = Path(__file__).parent / 'fixtures' / 'lie_detector'


def _probs(columns, frames=30, rng=None):
    """Synthetic per-frame column probabilities: {col: char} vivid in ~half the frames."""
    rng = rng or np.random.default_rng(0)
    width = cs.MODEL_W // 4
    probs = np.zeros((frames, len(cs.CHARSET) + 1, width), np.float32)
    probs[:, 0, :] = 1.0
    for t in range(frames):
        for col, ch in columns.items():
            if rng.random() < 0.5:
                probs[t, :, col] = 0.0
                probs[t, 1 + cs.CHARSET.index(ch), col] = 1.0
        decoy = int(rng.integers(width))                    # a drifting decoy: a new column every frame
        probs[t, :, decoy] = 0.0
        probs[t, 1 + cs.CHARSET.index('x'), decoy] = 1.0
    return probs


def test_decode_keeps_fixed_glyphs_and_drops_drifting_decoys():
    columns = {3: 'i', 4: 'i', 8: 'n', 13: 'g', 22: 'M', 23: 'M', 26: 'a', 38: 'r', 43: 'k'}
    text, confidence = cs.decode(_probs(columns))
    assert text == 'ingMark'
    assert confidence > 0.3


def test_decode_empty():
    assert cs.decode(np.zeros((0, len(cs.CHARSET) + 1, 48), np.float32)) == ('', 0.0)


@pytest.mark.skipif(not cs.StripReader().available, reason='model not exported')
def test_model_reads_recorded_maple2_strip():
    data = np.load(FIX / 'maple2_ingMark_strips.npz')
    text, _confidence = cs.decode(cs.StripReader().column_probs(list(data['strips'])))
    assert text.lower() == 'ingmark'


def test_pass_notice_ok_button_is_found():
    frame = np.zeros((768, 1366, 3), np.uint8)
    notice = cv2.imread(str(FIX / 'passed_notice.jpg'))
    frame[330:330 + notice.shape[0], 430:430 + notice.shape[1]] = notice
    point = _find_passed_ok(frame)
    assert point is not None and abs(point[0] - 683) <= 3 and abs(point[1] - 426) <= 3
    assert _find_passed_ok(np.zeros((768, 1366, 3), np.uint8)) is None


def _notifier_with_panel(monkeypatch, calls, solved):
    notifier_mod = importlib.import_module('src.modules.notifier')
    fake = notifier_mod.Notifier.__new__(notifier_mod.Notifier)
    fake._frame_counter = 3
    fake._captcha_detector = CaptchaDetector(confirm=1)
    panel = np.random.default_rng(0).integers(0, 120, (768, 1366, 3), dtype=np.uint8)
    crop = cv2.imread(str(FIX / 'panel_58s.jpg'))
    panel[290:290 + crop.shape[0], 380:380 + crop.shape[1]] = crop
    monkeypatch.setattr(notifier_mod, 'release_all_keys', lambda: calls.append('release'))
    monkeypatch.setattr(notifier_mod.config.state_manager, 'set_state', lambda s: calls.append(s.value))
    monkeypatch.setattr(type(notifier_mod.config.state_manager), 'state',
                        property(lambda _self: notifier_mod.BotState.ENABLED))
    monkeypatch.setattr(notifier_mod.lie_detector_solver, 'solve',
                        lambda frame, loc: calls.append(('solve', loc)) or solved)
    monkeypatch.setattr(notifier_mod.lie_detector_solver, 'record_until_gone',
                        lambda loc: calls.append('recording'))
    monkeypatch.setattr(fake, '_alert', lambda name, **k: calls.append(name), raising=False)
    monkeypatch.setattr(fake, '_ping', lambda name, **k: calls.append(name), raising=False)
    return fake, panel


def test_notifier_solves_then_resumes(monkeypatch):
    calls = []
    fake, panel = _notifier_with_panel(monkeypatch, calls, solved=True)
    assert fake._handle_lie_detector(panel) is True
    assert calls[:2] == ['Idle', 'release']
    assert calls[2][0] == 'solve' and abs(calls[2][1][0] - 403) <= 2
    assert calls[3:] == ['ding', 'Enabled']


def test_notifier_alerts_when_unsolved(monkeypatch):
    calls = []
    fake, panel = _notifier_with_panel(monkeypatch, calls, solved=False)
    assert fake._handle_lie_detector(panel) is True
    assert calls[3:] == ['recording', 'siren']
