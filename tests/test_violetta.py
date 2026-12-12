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


ROUND = json.loads((FIX / 'violetta_msea_round.json').read_text())   # real Maple2 round, figures per frame


def test_the_network_finds_the_four_figures_at_rest():
    finder = vt.MseaFinder()
    for k in range(3):                                     # real answer-window frames, in order
        figs = finder.figures(cv2.imread(str(FIX / f'violetta_msea_answer_{k}.png')))
    xs = sorted(x for x, y, s, score in figs[:4])
    assert len(figs) >= 4
    assert all(abs(x - c) <= 10 for x, c in zip(xs, vt.SLOT_CENTRES))


def _walk(mapping, fps=19.0, length=4.4, rest=0.5):
    """(t, figures) for a shuffle: rest, the figures cross in two depth rows, rest at their new slots."""
    frames = []
    for t in np.arange(0.0, length + 2 * rest, 1.0 / fps):
        p = float(np.clip((t - rest) / length, 0.0, 1.0))
        figs = []
        for start, end in enumerate(mapping):
            x = vt.SLOT_CENTRES[start] + (vt.SLOT_CENTRES[end] - vt.SLOT_CENTRES[start]) * (3 * p * p - 2 * p ** 3)
            depth = np.sin(np.pi * p) * (0.5 if start % 2 else -0.35)    # one row shrinks, the other grows
            figs.append((x, vt.REST_Y + 60 * depth, 1.0 + depth, 0.9))
        frames.append((float(t), figs))
    return frames


@pytest.mark.parametrize('mapping', [(1, 2, 3, 0), (2, 0, 3, 1), (3, 2, 1, 0), (1, 0, 3, 2)])
def test_a_shuffle_is_pinned_between_the_rest_slots(mapping):
    frames = _walk(mapping)
    for k in range(10, len(frames), 4):                    # figures missed now and then
        frames[k] = (frames[k][0], frames[k][1][1:])
    found, margin = vt.pin_shuffle(frames)
    assert tuple(found) == mapping and margin > 0


def test_the_real_round_gives_the_players_answers():
    """Replayed figures of the Maple2 round: her slot after each turn = what the player saw (1, 2, 4, 1)."""
    script = iter(ROUND['frames'])
    grey, cyan = _frame('reveal'), _frame('answer')

    class Finder:
        def figures(self, window, t=None):
            return [tuple(f) for f in current['figs']]
    tracker = vt.ViolettaTracker(Finder(), start_slot=ROUND['start_slot'] - 1)
    answers = []
    for current in script:
        result = tracker.update(cyan if current['cyan'] else grey, current['t'])
        if result is not None:
            answers.append(result.slot + 1)
    assert answers == ROUND['answers']


def test_the_tracker_answers_when_the_buttons_turn_cyan():
    mapping = (2, 0, 3, 1)
    frames = _walk(mapping)
    script = iter([f for _, f in frames] + [frames[-1][1]] * 2)

    class Finder:
        def figures(self, window, t=None):
            return next(script)
    tracker = vt.ViolettaTracker(Finder(), start_slot=1)
    grey, cyan = _frame('reveal'), _frame('answer')
    for t, _ in frames:
        assert tracker.update(grey, t) is None
    last = frames[-1][0]
    assert tracker.update(cyan, last + 0.05) is None       # one cyan frame could be a particle
    result = tracker.update(cyan, last + 0.1)
    assert result is not None and result.slot == mapping[1]


def _run_turns(shuffles, gap_s=0.5):
    """Feed shuffles (each a _walk) separated by answer windows; returns the TurnResults."""
    grey, cyan = _frame('reveal'), _frame('answer')
    current = []

    class Finder:
        def figures(self, window, t=None):
            return current[0]
    tracker = vt.ViolettaTracker(Finder(), start_slot=0)
    results, t0 = [], 0.0
    for frames in shuffles:
        for t, figs in frames:
            current[:] = [figs]
            tracker.update(grey, t0 + t)
        t0 += frames[-1][0]
        for k in range(int(gap_s / 0.05)):                   # the answer window, figures at their slots
            t0 += 0.05
            result = tracker.update(cyan, t0)
            if result is not None:
                results.append(result)
        t0 += 0.05
    return results


def test_a_missed_answer_window_loses_her_slot():
    one = _walk((1, 2, 3, 0))
    results = _run_turns([one])
    assert [r.slot for r in results] == [1]
    long_gap = _walk((1, 2, 3, 0), rest=3.0)                 # 10 s between answer windows: one was missed
    results = _run_turns([one, long_gap])
    assert results[-1].slot is None


def test_a_cyan_flicker_is_not_a_turn():
    results = _run_turns([_walk((1, 2, 3, 0)), _walk((0, 1, 2, 3), length=0.01, rest=0.4)])
    assert len(results) == 1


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
