"""Violetta Lie Detector: the tracker pieces on simulator frames, the fitter, the solver's clicks."""

import json
from pathlib import Path

import cv2
import numpy as np
import pytest

from src.common import config
from src.detection import violetta_tracker as vt
from src.modules import violetta_solver as vs

FIX = Path(__file__).parent / 'fixtures' / 'lie_detector'
META = json.loads((FIX / 'violetta_meta.json').read_text())   # simulator (game sprites), seed 4


def _frame(name):
    return cv2.imread(str(FIX / f'violetta_{name}.png'))


def test_window_and_button_state():
    frame = vt.load_sprite(vt.FRAME_PATH)
    assert vt.window_present(_frame('answer'), frame)
    assert not vt.window_present(np.zeros((318, 441, 3), np.uint8), frame)
    assert vt.buttons_active(_frame('answer'))
    assert not vt.buttons_active(_frame('reveal'))


def test_the_reveal_reads_the_made_up_violetta():
    reader = vt.RevealReader(vt.load_sprite(vt.SPECIAL_PATH), vt.load_sprite(vt.PLAIN_PATH))
    reader.update(_frame('reveal'), vt.SLOT_CENTRES)
    assert reader.slot() == META['target']


def test_the_network_finds_the_figures():
    xs = vt.NetFinder().xs(_frame('answer'))
    assert len(xs) == 4
    assert all(abs(x - t) <= 6 for x, t in zip(xs, META['answer_xs']))


def _scripted(perm, rest=(60.0, 164.0, 268.0, 372.0), fps=25.0, move=(1.0, 3.2), cyan=4.0):
    """(times, xs per frame): still, a linear reshuffle by PERM over MOVE (s), still until CYAN."""
    times = list(np.arange(0.0, cyan, 1.0 / fps))
    frames = []
    for t in times:
        p = np.clip((t - move[0]) / (move[1] - move[0]), 0, 1)
        frames.append(sorted(r + (rest[perm[i]] - r) * p for i, r in enumerate(rest)))
    return times, frames, list(rest)


@pytest.mark.parametrize('perm', [(1, 2, 3, 0), (2, 0, 3, 1), (0, 1, 3, 2), (3, 2, 1, 0)])
def test_a_reshuffle_is_recovered(perm):
    times, frames, rest = _scripted(perm)
    fit = vt.fit_shuffle(times, frames, rest, times[-1], times[-1] + 0.04, first_motion=1.0)
    assert fit.reshuffle and tuple(fit.moves[0]) == perm
    for start in range(4):
        assert vt.apply_moves(start, fit.moves, fit.reshuffle) == perm[start]


def test_the_tracker_answers_when_the_buttons_turn_cyan():
    perm = (2, 0, 3, 1)
    times, frames, _ = _scripted(perm)
    script = iter(frames + [frames[-1]] * 2)

    class Finder:
        def xs(self, window):
            return next(script)
    tracker = vt.ViolettaTracker(Finder(), start_slot=1)
    grey, cyan = _frame('reveal'), _frame('answer')
    for t in times:
        assert tracker.update(grey, t) is None
    assert tracker.update(cyan, times[-1] + 0.04) is None       # one cyan frame could be a particle
    result = tracker.update(cyan, times[-1] + 0.08)
    assert result is not None and result.slot == perm[1]


# --- the solver's clicks -----------------------------------------------------------

class _Capture:
    window = {'left': 100, 'top': 50}
    image_time = None

    def __init__(self, frames):
        self._frames = frames

    @property
    def frame(self):
        return self._frames[0].copy() if len(self._frames) == 1 else self._frames.pop(0).copy()


class _Tracker:
    """Answers once on the first frame, slot as given."""

    def __init__(self, slot):
        self.slot, self.done, self.reveal = slot, False, None

    def update(self, window, t):
        if self.done:
            return None
        self.done = True
        return vt.TurnResult(0, self.slot, [(0, 1, 2, 3)], 1.5)


def _solve(monkeypatch, tmp_path, slot, after_click):
    window = np.zeros((768, 1366, 3), np.uint8)
    window[200:518, 300:741] = _frame('answer')
    clicks = []
    capture = _Capture([window])

    def click(xy):
        clicks.append(xy)
        capture._frames = [after_click(window)]
    monkeypatch.setattr(config, 'capture', capture, raising=False)
    monkeypatch.setattr(vs, 'window_rect', lambda frame, family, last=None: (300, 200, 441, 318))
    monkeypatch.setattr(vs, 'TURNS', 1)
    monkeypatch.setattr(vs, 'RETRY_S', 0.0)
    solver = vs.ViolettaSolver(log_dir=str(tmp_path), click=click, tracker=_Tracker(slot))
    return solver.run(), clicks


def test_one_click_on_her_button_when_it_registers(monkeypatch, tmp_path):
    def grey(window):
        out = window.copy()
        out[200:518, 300:741] = _frame('reveal')             # buttons grey again
        return out
    summary, clicks = _solve(monkeypatch, tmp_path, slot=2, after_click=grey)
    bx, by = vs.BUTTON_CENTRES[2]
    assert clicks == [(100 + 300 + bx, 50 + 200 + by)]
    assert summary['clicks'] == 1 and (tmp_path / 'turns.jsonl').exists()


def test_a_second_click_only_when_the_first_did_not_register(monkeypatch, tmp_path):
    summary, clicks = _solve(monkeypatch, tmp_path, slot=0, after_click=lambda window: window)
    assert len(clicks) == vs.MAX_CLICKS_PER_TURN == 2


def test_no_click_without_a_start_slot(monkeypatch, tmp_path):
    summary, clicks = _solve(monkeypatch, tmp_path, slot=None, after_click=lambda window: window)
    assert clicks == [] and summary['clicks'] == 0
    assert config.cursor_owner is None                       # the mouse is handed back


def test_only_one_solver_runs_at_a_time(monkeypatch, tmp_path):
    assert vs._running.acquire(blocking=False)              # another solver is mid-round
    try:
        assert vs.ViolettaSolver(log_dir=str(tmp_path), click=lambda xy: None, tracker=_Tracker(1)).run() is None
    finally:
        vs._running.release()


def test_it_lets_go_when_the_window_never_shows(monkeypatch, tmp_path):
    frames = iter(range(10 ** 6))

    class Empty:
        window = {'left': 0, 'top': 0}
        image_time = None

        @property
        def frame(self):
            next(frames)
            return np.zeros((10, 10, 3), np.uint8)             # a new image each time, no window in it
    monkeypatch.setattr(config, 'capture', Empty(), raising=False)
    monkeypatch.setattr(vs, 'window_rect', lambda frame, family, last=None: None)
    summary = vs.ViolettaSolver(log_dir=str(tmp_path), click=lambda xy: None, tracker=_Tracker(1)).run()
    assert summary['stopped'] == 'no window' and config.cursor_owner is None
