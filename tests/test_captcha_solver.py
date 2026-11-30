"""Lie Detector captcha: strip reading, pass notice, notifier flow."""

import importlib
from pathlib import Path

import cv2
import numpy as np
import pytest
from src.detection import captcha_solver as cs
from src.detection.lie_detector import CaptchaDetector
from src.detection.lie_detector_variants import VariantDetector
from src.detection.starburst import StarburstDetector
from src.game import lie_detector as ld
from src.game.lie_detector import _find_pass_notice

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


def _scene(rng=0):
    return np.random.default_rng(rng).integers(0, 120, (768, 1366, 3), dtype=np.uint8)


def test_pass_notice_found_on_the_real_notice():
    frame = _scene()
    notice = cv2.imread(str(FIX / 'passed_notice_real.png'))   # Maple 03:27, crop at (470, 290)
    frame[290:290 + notice.shape[0], 470:470 + notice.shape[1]] = notice
    point = _find_pass_notice(frame)
    assert point is not None and abs(point[0] - 683) <= 2 and abs(point[1] - 427) <= 2


def test_pass_notice_needs_the_passed_text():
    frame = _scene()
    notice = cv2.imread(str(FIX / 'passed_notice_real.png')).copy()
    notice[20:75, :] = notice[20:21, :]   # same popup and OK, the message rows blanked to the header colour
    frame[290:290 + notice.shape[0], 470:470 + notice.shape[1]] = notice
    assert _find_pass_notice(frame) is None


def test_room_of_truth_is_not_a_pass():
    frame = np.zeros((768, 1366, 3), np.uint8)
    jail = cv2.imread(str(FIX / 'room_of_truth.jpg'))
    frame[80:80 + jail.shape[0], 380:380 + jail.shape[1]] = jail
    assert _find_pass_notice(frame) is None
    assert _find_pass_notice(_scene(1)) is None


def _notifier_with_panel(monkeypatch, calls, outcome):
    notifier_mod = importlib.import_module('src.modules.notifier')
    fake = notifier_mod.Notifier.__new__(notifier_mod.Notifier)
    fake._frame_counter = 3
    fake._captcha_detector = CaptchaDetector(confirm=1)
    fake._variant_detector = VariantDetector()
    fake._starburst_detector = StarburstDetector()
    panel = np.random.default_rng(0).integers(0, 120, (768, 1366, 3), dtype=np.uint8)
    crop = cv2.imread(str(FIX / 'panel_58s.jpg'))
    panel[290:290 + crop.shape[0], 380:380 + crop.shape[1]] = crop
    monkeypatch.setattr(notifier_mod, 'release_all_keys', lambda: calls.append('release'))
    monkeypatch.setattr(notifier_mod.config.state_manager, 'set_state', lambda s: calls.append(s.value))
    monkeypatch.setattr(type(notifier_mod.config.state_manager), 'state',
                        property(lambda _self: notifier_mod.BotState.ENABLED))
    monkeypatch.setattr(notifier_mod.lie_detector_solver, 'solve',
                        lambda frame, loc: calls.append(('solve', loc)) or outcome)
    monkeypatch.setattr(notifier_mod.lie_detector_solver, 'record_until_gone',
                        lambda loc, on_passed=None: calls.append('recording'))
    monkeypatch.setattr(fake, '_alert', lambda name, **k: calls.append(name), raising=False)
    monkeypatch.setattr(fake, '_ping', lambda name, **k: calls.append(name), raising=False)
    return fake, panel


def test_notifier_solves_then_resumes(monkeypatch):
    calls = []
    fake, panel = _notifier_with_panel(monkeypatch, calls, ld.PASSED)
    assert fake._handle_lie_detector(panel) is True
    assert calls[:2] == ['Idle', 'release']
    assert calls[2][0] == 'solve' and abs(calls[2][1][0] - 403) <= 2
    assert calls[3:] == ['ding', 'Enabled']


def test_notifier_alerts_when_unsolved(monkeypatch):
    calls = []
    fake, panel = _notifier_with_panel(monkeypatch, calls, ld.FAILED)
    assert fake._handle_lie_detector(panel) is True
    assert calls[3:] == ['recording', 'siren']


def test_notifier_resumes_quietly_after_false_alarm(monkeypatch):
    calls = []
    fake, panel = _notifier_with_panel(monkeypatch, calls, ld.FALSE_ALARM)
    assert fake._handle_lie_detector(panel) is True
    assert calls[3:] == ['Enabled']                  # no siren, no recording, no ding


class _Recorder:
    def __init__(self):
        self.events = []

    def event(self, kind, **data):
        self.events.append(kind)


def test_solver_calls_a_vanished_panel_a_false_alarm(monkeypatch):
    solver = ld.LieDetectorSolver(reader=type('R', (), {'available': True})())
    monkeypatch.setattr(solver, '_read', lambda *a: None)          # gone before a reading
    monkeypatch.setattr(solver, '_find_panel', lambda *a: None)    # and not back
    recorder = _Recorder()
    assert solver._attempts((900, 120), recorder) == ld.FALSE_ALARM
    assert 'false_alarm' in recorder.events


def test_solver_fails_when_a_read_panel_then_vanishes(monkeypatch):
    solver = ld.LieDetectorSolver(reader=type('R', (), {'available': True})())
    reads = iter([('abc', 0.3, 60, 'stable')])
    monkeypatch.setattr(solver, '_read', lambda *a: next(reads, None))
    monkeypatch.setattr(solver, '_enter', lambda *a, **k: None)
    monkeypatch.setattr(solver, '_outcome', lambda rec: (False, None))  # wrong, no panel after
    assert solver._attempts((900, 120), _Recorder()) == ld.FAILED


def test_align_undoes_a_one_column_jitter():
    probs = np.zeros((4, len(cs.CHARSET) + 1, 48), np.float32)
    probs[:, 0, :] = 1.0
    for col, cls in ((10, 1), (11, 1), (20, 2), (30, 3)):     # glyphs vivid in every frame
        probs[:, 0, col], probs[:, cls, col] = 0.0, 1.0
    jittered = probs.copy()
    jittered[1] = cs._shifted(probs[1], 1)
    aligned = cs.align(jittered)
    assert np.allclose(aligned[1][:, 5:40], probs[1][:, 5:40])


def test_aligned_mean_reads_recorded_maple2_strip_too():
    if not cs.StripReader().available:
        return
    data = np.load(FIX / 'maple2_ingMark_strips.npz')
    probs = cs.StripReader().column_probs(list(data['strips']))
    assert cs.decode(cs.align(probs))[0] == 'ingMark'


def test_align_does_not_wrap_an_edge_glyph_round():
    probs = np.zeros((3, len(cs.CHARSET) + 1, 48), np.float32)
    probs[:, 0, :] = 1.0
    for col in (0, 1, 46, 47):                       # glyphs at both edges, in every frame
        probs[:, 0, col], probs[:, 1, col] = 0.0, 1.0
    assert np.allclose(cs.align(probs), probs)       # nothing to undo: no frame moves
