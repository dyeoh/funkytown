"""Solver flow (Maple2 2026-11-30): momentary panel dips neither restart the reading nor use up
attempts, and a human pass resumes farming."""

from pathlib import Path

import cv2
import numpy as np
import pytest
from src.detection.captcha_solver import Reading
from src.detection.lie_detector import find_panel, strip_score
from src.game import lie_detector as ld

FIX = Path(__file__).parent / 'fixtures' / 'lie_detector'


def _scene(seed=0):
    return np.random.default_rng(seed).integers(0, 120, (768, 1366, 3), dtype=np.uint8)


def _pasted(name, at, seed=0):
    frame = _scene(seed)
    crop = cv2.imread(str(FIX / name))
    x, y = at
    frame[y:y + crop.shape[0], x:x + crop.shape[1]] = crop
    return frame


# A recorded panel on a client, and the same client without it: the strip shows on one, not the other.
PANEL = _pasted('panel_58s.jpg', (380, 290))
PANEL_LOC = find_panel(PANEL)[1]
EMPTY = _scene()
NOTICE = _pasted('passed_notice_real.png', (470, 290))      # the pass notice, its OK button at (683, 427)


def _checked(low_checks, count):
    """COUNT frames of the panel, with the client alone on the strip checks numbered in LOW_CHECKS (from 1)."""
    return [EMPTY if i % ld.PANEL_CHECK_EVERY == 0 and i // ld.PANEL_CHECK_EVERY in low_checks else PANEL
            for i in range(1, count + 1)]


@pytest.fixture(autouse=True)
def cursor_moves(monkeypatch):
    """No real mouse: the solver's cursor moves are collected here (screen px)."""
    moves = []
    monkeypatch.setattr(ld, 'mouse_move_to', lambda x, y: moves.append((x, y)))
    monkeypatch.setattr(ld, 'CURSOR_PARK_SETTLE_S', 0)
    return moves


class _Recorder:
    def __init__(self):
        self.events, self.strips = [], 0

    def frame(self, frame, force=False):
        pass

    def strip(self, crop, attempt):
        self.strips += 1

    def event(self, kind, **data):
        self.events.append(kind)

    def close(self):
        pass


class _Reader:
    """Stands in for the networks: answers 'abcd' and keeps the size of each reading."""
    available = True

    def __init__(self):
        self.sizes = []

    def read(self, strips):
        self.sizes.append(len(strips))
        return Reading('abcd', 1.0, ('abcd', 'abcd', 'abcd'))


def _solver(monkeypatch, frames):
    solver = object.__new__(ld.LieDetectorSolver)
    solver._reader = _Reader()
    monkeypatch.setattr(solver, '_frames', lambda deadline: iter(frames))
    return solver


def test_low_checks_count_up_and_reset():
    assert ld._next_low_checks(0, 0.5) == 1
    assert ld._next_low_checks(2, 0.5) == 3
    assert ld._next_low_checks(2, ld.STRIP_THRESHOLD) == 0


def test_a_short_dip_keeps_reading(monkeypatch):
    frames = _checked({2, 3}, 60)  # two low checks, then back
    solver = _solver(monkeypatch, frames)
    rec = _Recorder()
    # all 50 uncovered frames
    assert solver._read(PANEL_LOC, 1, deadline=None, recorder=rec) == ('abcd', 1.0, 50, 'time')
    assert solver._reader.sizes == [50]  # read once, at the end
    assert 'panel_moved_or_gone' not in rec.events
    assert rec.strips < 60  # frames while covered stay out of the reading


def test_a_lasting_drop_means_gone(monkeypatch):
    solver = _solver(monkeypatch, [EMPTY] * 60)
    rec = _Recorder()
    assert solver._read(PANEL_LOC, 1, deadline=None, recorder=rec) is None
    assert rec.events[-1] == 'panel_moved_or_gone' and rec.events.count('panel_dip') == ld.PANEL_GONE_CHECKS


def test_refinding_the_panel_costs_no_attempt(monkeypatch):
    solver = object.__new__(ld.LieDetectorSolver)
    solver._reader = type('R', (), {'available': True})()
    reads = iter([None] * 5 + [('abcd', 0.3, 70, 'frames')])
    monkeypatch.setattr(solver, '_read', lambda *a: next(reads))
    monkeypatch.setattr(solver, '_find_panel', lambda deadline, rec: (10, 10))
    entered = []
    monkeypatch.setattr(solver, '_enter', lambda answer, loc, clear: entered.append(clear))
    monkeypatch.setattr(solver, '_outcome', lambda rec: (True, None))
    assert solver._attempts((10, 10), _Recorder()) == ld.PASSED
    assert entered == [False]  # first answer: nothing to clear


def test_endless_relocations_give_up(monkeypatch):
    solver = object.__new__(ld.LieDetectorSolver)
    solver._reader = type('R', (), {'available': True})()
    monkeypatch.setattr(solver, '_read', lambda *a: None)
    monkeypatch.setattr(solver, '_find_panel', lambda deadline, rec: (10, 10))
    rec = _Recorder()
    assert solver._attempts((10, 10), rec) == ld.FAILED
    assert rec.events[-1] == 'gave_up'


@pytest.mark.parametrize('ok_seen', [True, False])
def test_human_pass_resumes_only_when_the_notice_shows(monkeypatch, ok_seen):
    frames = [EMPTY] * 4 + [NOTICE if ok_seen else EMPTY]     # the panel has gone; then the notice, or nothing
    solver = _solver(monkeypatch, frames)
    monkeypatch.setattr(ld, 'CaptchaRecorder', _Recorder)
    clicks = []
    monkeypatch.setattr(solver, '_click_ok', lambda frame, point, rec: clicks.append(point))
    resumed = []
    solver._record_human(PANEL_LOC, lambda: resumed.append(True))
    assert resumed == ([True] if ok_seen else [])
    assert len(clicks) == (1 if ok_seen else 0)
    assert all(abs(x - 683) <= 2 and abs(y - 427) <= 2 for x, y in clicks)


def test_dips_are_logged_with_their_score(monkeypatch):
    solver = _solver(monkeypatch, _checked({2}, 30))
    logged = []
    rec = _Recorder()
    rec.event = lambda kind, **data: logged.append((kind, data))
    solver._read(PANEL_LOC, 1, deadline=None, recorder=rec)
    low = round(float(strip_score(EMPTY, PANEL_LOC)), 3)
    assert low < ld.STRIP_THRESHOLD
    assert logged == [('panel_dip', {'attempt': 1, 'frame': 10, 'score': low}),
                      ('votes', {'attempt': 1, 'texts': ['abcd', 'abcd', 'abcd'], 'vote': 'abcd', 'listed': ''})]


def test_passed_answer_names_the_attempt_its_strips_were_recorded_under(monkeypatch):
    solver = object.__new__(ld.LieDetectorSolver)
    solver._reader = type('R', (), {'available': True})()
    read_attempts = []
    answers = iter([('wrng', 0.2, 70, 'frames'), ('rght', 0.3, 70, 'frames')])

    def read(panel_loc, attempt, deadline, recorder):
        read_attempts.append(attempt)
        return next(answers)
    monkeypatch.setattr(solver, '_read', read)
    monkeypatch.setattr(solver, '_enter', lambda answer, loc, clear: None)
    outcomes = iter([(False, (10, 10)), (True, None)])
    monkeypatch.setattr(solver, '_outcome', lambda rec: next(outcomes))
    logged = []
    rec = _Recorder()
    rec.event = lambda kind, **data: logged.append((kind, data))
    assert solver._attempts((10, 10), rec) == ld.PASSED
    assert ('passed_answer', {'attempt': read_attempts[-1], 'answer': 'rght'}) in logged
    assert read_attempts == [1, 2]


def _outcome_solver(monkeypatch, frames, notice_at=None):
    if notice_at is not None:
        frames = frames[:notice_at] + [NOTICE] + frames[notice_at + 1:]
    solver = _solver(monkeypatch, frames)
    monkeypatch.setattr(ld, 'SETTLE_S', 0)
    clicks = []
    monkeypatch.setattr(solver, '_click_ok', lambda frame, point, rec: clicks.append(point))
    return solver, clicks


def test_panel_gone_without_the_pass_notice_is_not_a_pass(monkeypatch):
    """4 wrong answers: the game removes the panel and jails the character (Room of Truth)."""
    solver, clicks = _outcome_solver(monkeypatch, [EMPTY] * 6)
    logged = []
    rec = _Recorder()
    rec.event = lambda kind, **data: logged.append(kind)
    assert solver._outcome(rec) == (False, None)
    assert logged == ['gone_no_notice'] and not clicks


def test_pass_notice_is_the_pass_and_gets_closed(monkeypatch):
    solver, clicks = _outcome_solver(monkeypatch, [EMPTY] * 6, notice_at=3)
    assert solver._outcome(_Recorder()) == (True, None)
    assert len(clicks) == 1 and abs(clicks[0][0] - 683) <= 2 and abs(clicks[0][1] - 427) <= 2


def test_a_new_panel_after_an_answer_is_a_wrong_answer(monkeypatch):
    solver, clicks = _outcome_solver(monkeypatch, [EMPTY, EMPTY, PANEL])
    assert solver._outcome(_Recorder()) == (False, PANEL_LOC)
    assert clicks == []


def test_each_attempt_gets_its_share_of_the_time_left(monkeypatch):
    now = [100.0]
    monkeypatch.setattr(ld.time, 'perf_counter', lambda: now[0])
    assert ld._slice_deadline(140.0, 1) == 110.0      # 40 s left over 4 tries
    assert ld._slice_deadline(140.0, 3) == 120.0      # over the last 2
    assert ld._slice_deadline(140.0, 4) == 140.0      # the last try gets all of it
    assert ld._slice_deadline(90.0, 2) == 100.0       # past the deadline: no time


def test_a_reading_is_read_frames_in_a_row_read_once(monkeypatch):
    solver = _solver(monkeypatch, [PANEL] * 200)
    rec = _Recorder()
    assert solver._read(PANEL_LOC, 1, deadline=None, recorder=rec) == ('abcd', 1.0, ld.READ_FRAMES, 'frames')
    assert solver._reader.sizes == [ld.READ_FRAMES] and rec.strips == ld.READ_FRAMES


@pytest.mark.parametrize('frames', [0, ld.MIN_READ_FRAMES - 1])
def test_too_few_frames_by_the_deadline_is_no_reading(monkeypatch, frames):
    solver = _solver(monkeypatch, [PANEL] * frames)
    rec = _Recorder()
    assert solver._read(PANEL_LOC, 1, deadline=None, recorder=rec) is None
    assert solver._reader.sizes == [] and rec.events == ['too_few_frames']


def test_the_fewest_frames_that_still_give_a_reading(monkeypatch):
    solver = _solver(monkeypatch, [PANEL] * ld.MIN_READ_FRAMES)
    reading = solver._read(PANEL_LOC, 1, deadline=None, recorder=_Recorder())
    assert reading == ('abcd', 1.0, ld.MIN_READ_FRAMES, 'time')


def test_a_too_short_reading_does_not_use_up_a_try(monkeypatch):
    solver = object.__new__(ld.LieDetectorSolver)
    solver._reader = type('R', (), {'available': True})()
    reads = iter([('ab', 0.1, 20, 'time'), ('abcd', 0.3, 70, 'frames')])
    attempts_read = []

    def read(panel_loc, attempt, deadline, recorder):
        attempts_read.append(attempt)
        return next(reads)
    monkeypatch.setattr(solver, '_read', read)
    entered = []
    monkeypatch.setattr(solver, '_enter', lambda answer, loc, clear: entered.append((answer, clear)))
    monkeypatch.setattr(solver, '_outcome', lambda rec: (True, None))
    assert solver._attempts((10, 10), _Recorder()) == ld.PASSED
    assert attempts_read == [1, 1] and entered == [('abcd', False)]


# ---------------------------------------------------------------------------
# Maple 2026-12-09: the panel grew a countdown row and the cursor sat on its strip
# ---------------------------------------------------------------------------

TALL_PANEL_AT = (352, 395)        # where the tall-panel crops were cut from the client
TALL_PANEL_LOC = (372, 440)       # the classic box's top-left in the client


def _recorded_frames(repeats):
    """The three recorded frames of the taller panel, each on a dark client, REPEATS times over."""
    frames = []
    for i in (1, 2, 3):
        crop = cv2.imread(str(FIX / f'panel_tall_cursor_{i}.png'))
        frame = np.full((768, 1366, 3), 24, np.uint8)
        x, y = TALL_PANEL_AT
        frame[y:y + crop.shape[0], x:x + crop.shape[1]] = crop
        frames.append(frame)
    return frames * repeats


def test_the_taller_panel_is_read_not_given_up_on(monkeypatch):
    # the real strip check on the recorded frames: the old whole-panel check called this panel gone
    solver = object.__new__(ld.LieDetectorSolver)
    monkeypatch.setattr(solver, '_frames', lambda deadline: iter(_recorded_frames(20)))
    solver._reader = _Reader()
    rec = _Recorder()
    reading = solver._read(TALL_PANEL_LOC, 1, deadline=None, recorder=rec)
    assert reading is not None and reading[0] == 'abcd'
    assert 'panel_dip' not in rec.events and 'panel_moved_or_gone' not in rec.events
    assert rec.strips == 60


@pytest.mark.parametrize('panel_loc, corner', [
    ((18, 513), 'top_right'),       # panel bottom-left (Maple2 2026-11-30)
    ((1060, 20), 'bottom_left'),    # panel top-right
    ((372, 440), 'top_right'),      # Maple 2026-12-09
])
def test_the_cursor_is_parked_far_from_the_panel_before_the_first_reading(monkeypatch, cursor_moves,
                                                                           panel_loc, corner):
    window = {'left': 100, 'top': 50, 'width': 1366, 'height': 768}
    monkeypatch.setattr(ld.config, 'capture', type('C', (), {'window': window})())
    solver = object.__new__(ld.LieDetectorSolver)
    solver._reader = type('R', (), {'available': True})()
    order = []
    monkeypatch.setattr(ld, 'mouse_move_to', lambda x, y: order.append(('move', x, y)))

    def read(*_args):
        order.append(('read',))
        return ('abcd', 0.3, 70, 'frames')

    monkeypatch.setattr(solver, '_read', read)
    monkeypatch.setattr(solver, '_enter', lambda answer, loc, clear: None)
    monkeypatch.setattr(solver, '_outcome', lambda rec: (True, None))
    assert solver._attempts(panel_loc, _Recorder()) == ld.PASSED
    assert order[0] == ('move', *ld.CursorSafety.get_safe_position(corner))
    assert order[1] == ('read',)


def test_the_cursor_is_parked_again_after_the_answer_before_the_outcome_is_watched(monkeypatch, cursor_moves):
    # Maple 2026-12-14: the answer box is where the pass notice appears; the cursor left on it hid the notice
    window = {'left': 100, 'top': 50, 'width': 1366, 'height': 768}
    monkeypatch.setattr(ld.config, 'capture', type('C', (), {'window': window})())
    solver = object.__new__(ld.LieDetectorSolver)
    solver._reader = type('R', (), {'available': True})()
    order = []
    monkeypatch.setattr(ld, 'mouse_move_to', lambda x, y: order.append('park'))
    monkeypatch.setattr(solver, '_read', lambda *a: order.append('read') or ('abcd', 0.3, 70, 'frames'))
    monkeypatch.setattr(solver, '_enter', lambda answer, loc, clear: order.append('enter'))
    monkeypatch.setattr(solver, '_outcome', lambda rec: order.append('outcome') or (True, None))
    assert solver._attempts((580, 205), _Recorder()) == ld.PASSED
    assert order == ['park', 'read', 'enter', 'park', 'outcome']


def test_no_window_no_cursor_move(monkeypatch, cursor_moves):
    monkeypatch.setattr(ld.config, 'capture', type('C', (), {'window': None})())
    ld._park_cursor((372, 440))
    assert cursor_moves == []


def test_a_failing_cursor_park_does_not_stop_the_solve(monkeypatch):
    window = {'left': 100, 'top': 50, 'width': 1366, 'height': 768}
    monkeypatch.setattr(ld.config, 'capture', type('C', (), {'window': window})())

    def broken(x, y):
        raise OSError('driver gone')
    monkeypatch.setattr(ld, 'mouse_move_to', broken)
    ld._park_cursor((372, 440))          # logs, does not raise


def test_nothing_is_typed_once_the_panel_has_gone(monkeypatch):
    # the panel closed during the last frames of a reading: its answer must not go into the game
    solver = object.__new__(ld.LieDetectorSolver)
    solver._reader = type('R', (), {'available': True})()
    monkeypatch.setattr(solver, '_read', lambda *a: ('abcd', 0.3, 70, 'frames'))
    monkeypatch.setattr(solver, '_find_panel', lambda deadline, rec: None)
    entered = []
    monkeypatch.setattr(solver, '_enter', lambda answer, loc, clear: entered.append(answer))
    blank = np.zeros((768, 1366, 3), np.uint8)
    monkeypatch.setattr(ld.config, 'capture', type('C', (), {'window': None, 'frame': blank})())
    rec = _Recorder()
    assert solver._attempts((372, 440), rec) == ld.FAILED
    assert entered == [] and 'panel_gone_before_typing' in rec.events


def test_the_answer_is_typed_while_the_panel_shows(monkeypatch):
    solver = object.__new__(ld.LieDetectorSolver)
    solver._reader = type('R', (), {'available': True})()
    monkeypatch.setattr(solver, '_read', lambda *a: ('abcd', 0.3, 70, 'frames'))
    entered = []
    monkeypatch.setattr(solver, '_enter', lambda answer, loc, clear: entered.append(answer))
    monkeypatch.setattr(solver, '_outcome', lambda rec: (True, None))
    frame = _recorded_frames(1)[0]
    monkeypatch.setattr(ld.config, 'capture', type('C', (), {'window': None, 'frame': frame})())
    assert solver._attempts(TALL_PANEL_LOC, _Recorder()) == ld.PASSED
    assert entered == ['abcd']


# ---------------------------------------------------------------------------
# The answer with the NPC/monster names (2026-12-18): logged always, typed unless the setting is off
# ---------------------------------------------------------------------------

def _setting(monkeypatch, on):
    monkeypatch.setattr(ld.local_settings, 'get',
                        lambda key, default=None: on if key == ld.SETTING_NAME_LIST else default)


@pytest.mark.parametrize('on, listed, typed', [
    (False, 'FurPu', 'FurvPu'),        # off: the networks' vote, whatever the names say
    (True, 'FurPu', 'FurPu'),          # on: the names' answer
    (True, '', 'FurvPu'),              # no name list: the vote
    (True, 'Dave&Ir', 'Dave&Ir'),      # symbols the typer has keys for
    (True, 'Fiancée', 'FurvPu'),       # a character it has no key for: the vote
])
def test_the_names_answer_is_typed_only_with_the_setting_on(monkeypatch, on, listed, typed):
    _setting(monkeypatch, on)
    assert ld._answer_to_type(Reading('FurvPu', 1.0, ('FurvPu',) * 3, listed)) == typed


def test_the_names_answer_is_typed_when_the_setting_is_not_there(monkeypatch):
    monkeypatch.setattr(ld.local_settings, 'get', lambda key, default=None: default)   # a config without the key
    assert ld._answer_to_type(Reading('lmpe', 1.0, ('lmpe',) * 3, 'Impe')) == 'Impe'


def test_the_typed_answer_comes_from_the_setting_and_both_are_logged(monkeypatch):
    _setting(monkeypatch, True)
    solver = _solver(monkeypatch, [PANEL] * ld.READ_FRAMES)
    solver._reader.read = lambda strips: Reading('FurvPu', 2 / 3, ('FurvPu', 'FurPu', 'FurvPu'), 'FurPu')
    logged = []
    rec = _Recorder()
    rec.event = lambda kind, **data: logged.append((kind, data))
    assert solver._read(PANEL_LOC, 1, deadline=None, recorder=rec)[0] == 'FurPu'
    assert ('votes', {'attempt': 1, 'texts': ['FurvPu', 'FurPu', 'FurvPu'], 'vote': 'FurvPu',
                      'listed': 'FurPu'}) in logged


@pytest.mark.parametrize('ch, key', [
    ('a', ('a', False)), ('A', ('a', True)), ('7', ('7', False)),
    ('&', ('7', True)), ('!', ('1', True)), ("'", ("'", False)), ('.', ('.', False)), ('-', ('-', False)),
    ('é', None), ('\u2019', None),
])
def test_keys_of_answer_characters(ch, key):
    assert ld._key_of(ch) == key


def test_an_ampersand_is_shift_7_and_shift_is_let_go(monkeypatch):
    keys = []
    monkeypatch.setattr(ld, 'key_down', lambda key: keys.append(('down', key)))
    monkeypatch.setattr(ld, 'key_up', lambda key: keys.append(('up', key)))
    monkeypatch.setattr(ld, 'operational_press', lambda key, n, **_: keys.append(('press', key)))
    for ch in 'e&I':
        ld._type_char(ch)
    assert keys == [('press', 'e'), ('down', 'shift'), ('press', '7'), ('up', 'shift'),
                    ('down', 'shift'), ('press', 'i'), ('up', 'shift')]


# --- what a solve does after its last attempt ----------------------------------------------


def _ended_with(monkeypatch, outcome):
    """A solve whose attempts end with OUTCOME: (what it returned, its events, tail recordings)."""
    solver = object.__new__(ld.LieDetectorSolver)
    solver._reader = _Reader()
    recorder = _Recorder()
    monkeypatch.setattr(ld, 'CaptchaRecorder', lambda: recorder)
    tails = []
    monkeypatch.setattr(solver, '_record_tail', lambda rec: tails.append(rec))
    monkeypatch.setattr(solver, '_attempts', lambda panel_loc, rec: outcome)
    return solver.solve(np.zeros((2, 2, 3), np.uint8), (10, 10)), recorder.events, tails


def test_a_failed_solve_returns_without_the_tail_recording(monkeypatch):
    # the Notifier sounds the siren only once solve returns: every second here is the person's
    returned, events, tails = _ended_with(monkeypatch, ld.FAILED)
    assert returned == ld.FAILED
    assert tails == []
    assert events[-1] == 'outcome'


@pytest.mark.parametrize('outcome', [ld.PASSED, ld.FALSE_ALARM])
def test_a_solve_that_did_not_fail_still_records_the_tail(monkeypatch, outcome):
    returned, events, tails = _ended_with(monkeypatch, outcome)
    assert returned == outcome
    assert len(tails) == 1
    assert events[-1] == 'outcome'


def test_a_solve_that_raised_counts_as_failed_and_skips_the_tail(monkeypatch):
    recorder = _Recorder()
    monkeypatch.setattr(ld, 'CaptchaRecorder', lambda: recorder)
    solver = object.__new__(ld.LieDetectorSolver)
    solver._reader = _Reader()
    tails = []
    monkeypatch.setattr(solver, '_record_tail', lambda rec: tails.append(rec))
    monkeypatch.setattr(solver, '_attempts', lambda *a: (_ for _ in ()).throw(RuntimeError('a step broke')))
    with pytest.raises(RuntimeError):
        solver.solve(np.zeros((2, 2, 3), np.uint8), (10, 10))
    assert tails == []
    assert recorder.events[-1] == 'outcome'
