"""The Lie Detector starburst notice: detection on real frames, the clicker, mouse ownership."""

import importlib
import json
import threading
import time
from collections import deque
from pathlib import Path
from types import SimpleNamespace

import cv2
import numpy as np
import pytest

from src.common import config
from src.detection import starburst as sb
from src.modules import starburst_clicker as sc

FIX = Path(__file__).parent / 'fixtures' / 'lie_detector'
POSITIVES = ['starburst_countdown09.jpg', 'starburst_green.jpg', 'starburst_pink.jpg', 'starburst_covered.jpg',
             # Maple 2026-12-08: a round, soft blob, plain yellow text (the others: jagged, text in colours)
             'starburst_round.jpg', 'starburst_round_covered.jpg']
NEGATIVES = ['starburst_neg_effects1.jpg', 'starburst_neg_effects2.jpg', 'starburst_neg_effects3.jpg',
             'starburst_neg_jail.jpg', 'room_of_truth.jpg', 'figure_countdown_play.jpg',
             'figure_standby_window.png', 'panel_58s.jpg']
# Maple2 2026-12-09: drawn turned ~12 degrees clockwise, dim grey text on wavy stripes (crops around it)
TILTED = ['starburst_tilted_1.png', 'starburst_tilted_2.png', 'starburst_tilted_3.png']
TILT_SEEN = 12
# Maple 2026-12-18, Maple2 2026-12-20: an elite boss's banner under a green rune message, taken for
# a notice (lossless crops of the frames it was confirmed on, and of one a moment before)
BOSS_BANNER = ['starburst_neg_boss_banner_1.png', 'starburst_neg_boss_banner_2.png', 'starburst_neg_boss_banner_3.png']
# A third bot, 2026-12-19: the faintest notice recorded that was found (turned 16 degrees, dim text):
# of all confirming sightings on record these show the least of some text line
TURNED_FAINT = ['starburst_turned_faint_1.png', 'starburst_turned_faint_2.png']
# Another machine, 2026-12-21 (jailed, never detected): a zigzag of rainbow stripes, the text turned 7 degrees,
# at one place for the whole minute (lossless crops of three of its frames, 5 to 55 s into the countdown)
RAINBOW = ['starburst_rainbow_1.png', 'starburst_rainbow_2.png', 'starburst_rainbow_3.png']
RAINBOW_TILT = 7
ROUND = len(sb.TILTS) + sb.PIN_CHECKS + 1     # updates that show a still frame at every tilt and confirm it


@pytest.mark.parametrize('name', POSITIVES)
def test_the_notice_is_found_in_real_frames(name):
    frame = cv2.imread(str(FIX / name))
    found = sb.find_starburst(frame)
    assert found is not None and found.score >= sb.MIN_SCORE
    x, y, w, h = found.box
    assert x <= found.centre[0] <= x + w and y <= found.centre[1] <= y + h


@pytest.mark.parametrize('name', NEGATIVES)
def test_nothing_else_looks_like_it(name):
    frame = cv2.imread(str(FIX / name))
    assert sb.find_starburst(frame) is None


def test_the_countdown_frame_click_target_is_on_the_text():
    found = sb.find_starburst(cv2.imread(str(FIX / 'starburst_countdown09.jpg')))
    assert abs(found.centre[0] - 224) <= 6 and abs(found.centre[1] - 282) <= 6   # "Activated"/"To enter" gap


def test_detector_confirms_a_confident_sighting_at_once():
    detector = sb.StarburstDetector()
    assert detector.update(cv2.imread(str(FIX / 'starburst_green.jpg')))
    assert not sb.StarburstDetector().update(cv2.imread(str(FIX / 'starburst_neg_effects1.jpg')))


# --- text that scores like the notice ---------------------------------------------

def _edge_picture_score(frame):
    """The best upright score on the yes-or-no edge picture: what the text was matched on until 2026-12-21."""
    small = cv2.resize(frame, None, fx=sb.WORK_SCALE, fy=sb.WORK_SCALE, interpolation=cv2.INTER_AREA)
    template, _full = sb._template()
    edges = (sb.edge_map(small) > sb.EDGE_MIN).astype(np.uint8) * 255
    scores = cv2.matchTemplate(edges, template, cv2.TM_CCOEFF_NORMED)
    scores[~np.isfinite(scores)] = 0
    return float(scores.max())


@pytest.mark.parametrize('name', BOSS_BANNER)
def test_a_boss_banner_scored_like_a_notice_on_edges_and_lacks_its_lines(name):
    frame = cv2.imread(str(FIX / name))
    assert _edge_picture_score(frame) >= sb.MIN_SCORE       # why it was taken for one: two checks of this
    found = sb.best_match(frame)
    assert sb.HOLD_MIN <= found.score < sb.MIN_SCORE        # on strokes: under the bar, and still a near miss
    assert sb.lines_present(frame, found) < sb.CONFIRM_LINES
    assert not sb.has_every_line(frame, found)


@pytest.mark.parametrize('name', BOSS_BANNER)
def test_the_detector_does_not_take_a_boss_banner_for_the_notice(name):
    # also not by the turned check: turned back by a degree the banner scores 0.54-0.57
    n, _found = _confirmed_after(cv2.imread(str(FIX / name)), updates=3 * ROUND)
    assert n is None


@pytest.mark.parametrize('name', TURNED_FAINT)
def test_the_faintest_notice_on_record_still_has_every_line_and_is_confirmed(name):
    frame = cv2.imread(str(FIX / name))
    n, found = _confirmed_after(frame)
    assert n is not None and n <= ROUND
    assert found.angle and sb.has_every_line(frame, found)


@pytest.mark.parametrize('name', RAINBOW)
def test_a_notice_on_rainbow_stripes_is_confirmed_at_its_tilt(name):
    frame = cv2.imread(str(FIX / name))
    n, found = _confirmed_after(frame)
    assert n is not None and n <= ROUND
    assert abs(found.angle - RAINBOW_TILT) <= sb.TILT_STEP
    assert abs(found.centre[0] - 200) <= 25 and abs(found.centre[1] - 195) <= 25     # the text, mid-crop
    assert sb.has_every_line(frame, found)


@pytest.mark.parametrize('name', RAINBOW)
def test_the_stripes_drown_the_edge_picture_and_not_the_stroke_picture(name):
    """Why it was missed: a stripe is an edge too. What it is not is one pixel wide."""
    turned, _back = sb._turned_back(cv2.imread(str(FIX / name)), RAINBOW_TILT)
    assert _edge_picture_score(turned) < sb.DIM_MIN           # under every bar the detector has
    assert sb.score_frame(turned)[0] >= sb.MIN_SCORE


def test_a_stroke_shows_and_a_ramp_does_not():
    ramp = np.tile(np.arange(0, 240, 6, dtype=np.uint8), (40, 1))
    plain = cv2.merge([ramp, ramp, ramp])
    inside = (slice(None), slice(1, -1))                        # the picture's own border column is one step of the ramp
    assert sb.stroke_map(plain)[inside].max() == 0              # a steep ramp (6 a pixel): an edge everywhere, no stroke
    lighter, darker, wide = plain.copy(), plain.copy(), plain.copy()
    lighter[:, 20, 1] = 255                                     # one pixel wide, in one colour channel
    darker[:, 20] = 0
    wide[:, 17:24] = 255
    assert sb.stroke_map(lighter)[:, 20].min() == 255 and sb.stroke_map(lighter)[:, 23:-1].max() == 0
    assert sb.stroke_map(darker)[:, 20].min() == 255
    assert sb.stroke_map(wide)[:, 19:22].max() == 0             # seven pixels wide: its inside is no stroke
    assert sb.stroke_map(ramp)[inside].max() == 0               # a grey picture is taken too


def test_a_stroke_counts_in_full_from_the_cap_on():
    flat = np.full((20, 20, 3), 100, np.uint8)
    faint, strong, glaring = flat.copy(), flat.copy(), flat.copy()
    faint[:, 10] = 100 + sb.STROKE_CAP // 2
    strong[:, 10] = 100 + sb.STROKE_CAP
    glaring[:, 10] = 255
    assert 120 <= sb.stroke_map(faint)[5, 10] <= 130            # half the cap: half white
    assert sb.stroke_map(strong)[5, 10] == sb.stroke_map(glaring)[5, 10] == 255


@pytest.mark.parametrize('name', POSITIVES)
def test_real_notices_have_every_line(name):
    frame = cv2.imread(str(FIX / name))
    assert sb.has_every_line(frame, sb.find_starburst(frame))


# --- a notice drawn turned -------------------------------------------------------

def _confirmed_after(frame, updates=ROUND):
    """(the update at which a fresh detector confirmed the still FRAME, its sighting) or (None, None)."""
    detector = sb.StarburstDetector()
    for n in range(1, updates + 1):
        if detector.update(frame):
            return n, detector.last
    return None, None


@pytest.mark.parametrize('name', TILTED)
def test_a_turned_notice_is_missed_upright_and_found_at_its_tilt(name):
    frame = cv2.imread(str(FIX / name))
    assert sb.find_starburst(frame) is None                     # what happened on Maple2
    found = sb.best_of(frame, sb.tilts_near(TILT_SEEN))
    assert sb.is_notice(found) and found.angle


@pytest.mark.parametrize('name', TILTED)
def test_the_detector_confirms_a_turned_notice_within_one_round(name):
    n, found = _confirmed_after(cv2.imread(str(FIX / name)))
    assert n is not None and n <= ROUND
    assert abs(found.angle - TILT_SEEN) <= sb.TILT_FINE


@pytest.mark.parametrize('name, centre', [
    ('starburst_tilted_1.png', (232, 221)), ('starburst_tilted_3.png', (238, 232)),
])
def test_a_turned_notice_is_clicked_on_its_text(name, centre):
    # the centre is in the real frame's px: between "Activated" and "To enter, first" on the blob
    found = sb.best_of(cv2.imread(str(FIX / name)), sb.tilts_near(TILT_SEEN))
    assert abs(found.centre[0] - centre[0]) <= 8 and abs(found.centre[1] - centre[1]) <= 8
    x, y, w, h = found.box
    assert (x + w // 2, y + h // 2) == found.centre


@pytest.mark.parametrize('name', POSITIVES)
def test_upright_notices_are_still_confirmed_upright(name):
    n, found = _confirmed_after(cv2.imread(str(FIX / name)), updates=sb.CONFIRM_CHECKS)
    assert n is not None and found.angle == 0


@pytest.mark.parametrize('name', NEGATIVES)
def test_nothing_else_is_confirmed_at_any_tilt(name):
    assert _confirmed_after(cv2.imread(str(FIX / name))) == (None, None)


def _scripted_matches(monkeypatch, by_tilt, lines=1.0):
    """best_match answers from BY_TILT: tilt -> list of scores, one per call (the last one repeats).

    A scripted match has no picture behind it, so the share of its text lines is LINES (all there).
    """
    def best_match(frame, tilt=0.0):
        scores = by_tilt.get(tilt, [0.2])
        score = scores.pop(0) if len(scores) > 1 else scores[0]
        return sb.Starburst(score=score, box=(316, 228, 168, 144), centre=(400, 300), angle=float(tilt))
    monkeypatch.setattr(sb, 'best_match', best_match)
    monkeypatch.setattr(sb, 'score_frame', lambda frame: (0.2, (0, 0)))
    monkeypatch.setattr(sb, 'lines_present', lambda frame, found: lines)


def _updates(detector, n):
    return [detector.update(_FRAME) for _ in range(n)]


def test_one_good_tilted_check_is_not_yet_a_notice(monkeypatch):
    # 0.56 once at -18 (the first tilt of the round), then nothing: pinned, three checks, dropped
    _scripted_matches(monkeypatch, {sb.TILTS[0]: [0.56, 0.3]})
    detector = sb.StarburstDetector()
    assert _updates(detector, 1 + sb.PIN_CHECKS + 2) == [False] * (sb.PIN_CHECKS + 3)


def test_two_sightings_at_a_pinned_tilt_confirm_only_with_one_sure(monkeypatch):
    _scripted_matches(monkeypatch, {sb.TILTS[0]: [0.51, 0.53, 0.53, 0.53]})    # never TILTED_SURE
    assert not any(_updates(sb.StarburstDetector(), 1 + sb.PIN_CHECKS))
    _scripted_matches(monkeypatch, {sb.TILTS[0]: [0.51, 0.53, 0.56]})
    assert _updates(sb.StarburstDetector(), 3) == [False, False, True]


def test_sightings_at_a_pinned_tilt_do_not_confirm_without_every_text_line(monkeypatch):
    # the same scores as the confirming run above, of a match with a text line missing: a banner turned back
    _scripted_matches(monkeypatch, {sb.TILTS[0]: [0.51, 0.53, 0.56]}, lines=sb.CONFIRM_LINES - 0.01)
    assert not any(_updates(sb.StarburstDetector(), 1 + sb.PIN_CHECKS + 2))
    _scripted_matches(monkeypatch, {sb.TILTS[0]: [0.51, 0.53, 0.56]}, lines=sb.CONFIRM_LINES)
    assert _updates(sb.StarburstDetector(), 3) == [False, False, True]


def test_an_upright_match_does_not_confirm_without_every_text_line(monkeypatch):
    score = (sb.MIN_SCORE + sb.CONFIDENT) / 2
    monkeypatch.setattr(sb, 'score_frame', lambda frame: (score, (316, 228)))
    monkeypatch.setattr(sb, 'best_match', lambda frame, tilt=0.0: None)          # nothing at any tilt
    monkeypatch.setattr(sb, 'lines_present', lambda frame, found: sb.CONFIRM_LINES - 0.01)
    assert not any(_updates(sb.StarburstDetector(), 2 * sb.CONFIRM_CHECKS))
    monkeypatch.setattr(sb, 'score_frame', lambda frame: (sb.CONFIDENT, (316, 228)))  # however sure the score
    assert not any(_updates(sb.StarburstDetector(), 2))
    monkeypatch.setattr(sb, 'lines_present', lambda frame, found: sb.CONFIRM_LINES)
    monkeypatch.setattr(sb, 'score_frame', lambda frame: (score, (316, 228)))
    assert _updates(sb.StarburstDetector(), sb.CONFIRM_CHECKS) == [False] * (sb.CONFIRM_CHECKS - 1) + [True]


def test_a_confirmed_turned_notice_is_followed_until_it_has_gone(monkeypatch):
    _scripted_matches(monkeypatch, {sb.TILTS[0]: [0.56, 0.56, 0.56, 0.6, 0.3]})
    detector = sb.StarburstDetector()
    assert _updates(detector, 4) == [False, False, True, True]
    assert _updates(detector, sb.GONE_CHECKS) == [False] * sb.GONE_CHECKS
    assert detector._pin is None                                # back to the round of tilts


def test_reset_forgets_a_pinned_tilt_and_the_upright_streak(monkeypatch):
    _scripted_matches(monkeypatch, {sb.TILTS[0]: [0.56]})
    detector = sb.StarburstDetector()
    detector.update(_FRAME)
    detector._streak = 1
    detector.reset()
    assert detector._pin is None and detector._streak == 0


SWEEP_FRAMES = -(-len(sb.TILTS) // sb.SWEEP_PER_FRAME)     # frames in which every other tilt is tried


def test_the_tracker_takes_its_own_tilt_at_once_and_another_on_the_second_frame(monkeypatch):
    _scripted_matches(monkeypatch, {0.0: [0.8, 0.2], 12: [0.6]})
    tracker = sb.NoticeTracker()
    assert tracker.find(_FRAME)[1] is True                      # upright, the tilt it knows
    seen = []                                                   # now turned: the sweep finds it, not yet used
    for _ in range(SWEEP_FRAMES):
        found, is_it = tracker.find(_FRAME)
        seen.append((found.angle, is_it))
        if found.angle == 12:
            break
    assert seen[-1] == (12, False) and not any(is_it for _angle, is_it in seen)
    found, is_it = tracker.find(_FRAME)                         # the next frame: there again, same place
    assert is_it is True and tracker.tilt == 12
    assert tracker.find(_FRAME)[1] is True                      # its own tilt now: at once


def test_the_tracker_tries_every_other_tilt_within_a_few_frames(monkeypatch):
    tried = []

    def best_match(frame, tilt=0.0):
        tried.append(tilt)
        return sb.Starburst(score=0.2, box=(316, 228, 168, 144), centre=(400, 300), angle=float(tilt))
    monkeypatch.setattr(sb, 'best_match', best_match)
    tracker = sb.NoticeTracker()
    for _ in range(SWEEP_FRAMES):
        tried_before = len(tried)
        tracker.find(_FRAME)
        assert len(tried) - tried_before == 1 + sb.SWEEP_PER_FRAME     # its own tilt and a few others
    assert set(tried) == {0.0, *sb.TILTS}


def test_a_sighting_at_another_tilt_that_is_not_there_again_is_dropped(monkeypatch):
    _scripted_matches(monkeypatch, {sb.TILTS[0]: [0.6, 0.3]})    # one frame of something, at a tilt swept
    tracker = sb.NoticeTracker()
    assert tracker.find(_FRAME)[1] is False
    assert tracker.find(_FRAME)[1] is False
    assert tracker.tilt == 0 and tracker._other is None


def test_a_followed_turned_notice_holds_a_little_under_the_bar(monkeypatch):
    # effects over a dim turned notice: 0.50 at its own tilt still counts, at any other tilt it would not
    _scripted_matches(monkeypatch, {12: [0.50]})
    assert sb.NoticeTracker(tilt=12).find(_FRAME)[1] is True
    _scripted_matches(monkeypatch, {12: [0.48]})
    assert sb.NoticeTracker(tilt=12).find(_FRAME)[1] is False
    _scripted_matches(monkeypatch, {sb.TILTS[0]: [0.56, 0.56, 0.56, 0.50, 0.48]})
    detector = sb.StarburstDetector()
    assert _updates(detector, 5) == [False, False, True, True, False]


def test_confirming_sightings_may_drift(monkeypatch):
    # each sighting is compared with the one before, not with the first
    places = iter([(400, 300), (425, 300), (450, 300), (475, 300)])

    def best_match(frame, tilt=0.0):
        if tilt != sb.TILTS[0]:
            return sb.Starburst(score=0.2, box=(0, 0, 168, 144), centre=(84, 72), angle=float(tilt))
        x, y = next(places)
        return sb.Starburst(score=0.56, box=(x - 84, y - 72, 168, 144), centre=(x, y), angle=float(tilt))
    monkeypatch.setattr(sb, 'best_match', best_match)
    monkeypatch.setattr(sb, 'score_frame', lambda frame: (0.2, (0, 0)))
    monkeypatch.setattr(sb, 'lines_present', lambda frame, found: 1.0)           # scripted: every line there
    assert _updates(sb.StarburstDetector(), 3) == [False, False, True]


def test_the_tracker_reports_nothing_found_with_the_best_match(monkeypatch):
    _scripted_matches(monkeypatch, {})
    found, is_it = sb.NoticeTracker(tilt=12).find(_FRAME)
    assert is_it is False and found is not None and found.score == 0.2


# --- clicker -------------------------------------------------------------------

class _Clock:
    def __init__(self):
        self.t = 0.0

    def __call__(self):
        return self.t

    def sleep(self, s):
        self.t += max(s, 0.01)


class _Capture:
    """A new frame object on every read (the clicker waits for new images)."""

    window = {'left': 100, 'top': 50}

    @property
    def frame(self):
        return np.zeros((768, 1366, 3), np.uint8)


def _sighting(cx, cy, score=0.8):
    return sb.Starburst(score=score, box=(cx - 84, cy - 72, 168, 144), centre=(cx, cy))


def _clicker(monkeypatch, tmp_path, script):
    """(clicker, clock, clicks): the notice is where SCRIPT(clicks so far, time) says, or hidden (None)."""
    clock, clicks = _Clock(), []
    nothing = _sighting(84, 72, score=0.2)                  # what the detector matches best without a notice
    monkeypatch.setattr(config, 'capture', _Capture(), raising=False)
    monkeypatch.setattr(sc.time, 'sleep', clock.sleep)
    _track_with(monkeypatch, lambda frame: script(len(clicks), clock.t), nothing)
    monkeypatch.setattr(sc, '_text_change', lambda *a: 0.0)
    monkeypatch.setattr(sc, 'release_all_keys', lambda: None)
    clicker = sc.StarburstClicker(log_dir=str(tmp_path), click=lambda xy: clicks.append((clock.t, xy)),
                                  clock=clock)
    return clicker, clock, clicks


def _track_with(monkeypatch, where, nothing=None):
    """The clicker's tracker finds the notice where WHERE(frame) says (None: not there, NOTHING matched)."""
    class Tracker:
        def __init__(self, tilt=0.0, seen=None):
            self.tilt = tilt
            self.jumps = []

        def find(self, frame, now=None):
            found = where(frame)
            return (found or nothing), found is not None

        def clicked(self, spot):
            self.jumps.append(tuple(spot))

        def jumped(self):
            pass
    monkeypatch.setattr(sc, 'NoticeTracker', Tracker)


def _run(monkeypatch, tmp_path, script):
    """Run the clicker once and let its images reach the disk; (summary, clicks)."""
    clicker, _clock, clicks = _clicker(monkeypatch, tmp_path, script)
    summary = clicker.run()
    clicker.finish_writing()
    return summary, clicks


def test_clicks_once_per_move_and_never_faster_than_the_gap(monkeypatch, tmp_path):
    # the notice moves after each click; gone after the 4th
    spots = [(400, 300), (700, 200), (300, 500), (900, 400)]

    def script(n, t):
        return None if n >= 4 else _sighting(*spots[n])

    summary, clicks = _run(monkeypatch, tmp_path, script)
    assert summary['clicks'] == 4 and summary['stopped'] == 'gone'
    assert [xy for _, xy in clicks] == [(500, 350), (800, 250), (400, 550), (1000, 450)]   # + client origin
    gaps = [b - a for (a, _), (b, _) in zip(clicks, clicks[1:])]
    assert min(gaps) >= sc.MIN_CLICK_GAP_S
    assert (tmp_path / 'clicks.jsonl').exists() and (tmp_path / 'summary.json').exists()


def test_without_an_effect_it_waits_the_full_click_wait(monkeypatch, tmp_path):
    summary, clicks = _run(monkeypatch, tmp_path, lambda n, t: None if n >= 2 else _sighting(400, 300))
    assert summary['clicks'] == 2
    assert clicks[1][0] - clicks[0][0] >= sc.CLICK_WAIT_S


def test_stops_at_max_clicks(monkeypatch, tmp_path):
    summary, clicks = _run(monkeypatch, tmp_path, lambda n, t: _sighting(400 + 50 * (n % 2), 300))
    assert summary['clicks'] == sc.MAX_CLICKS and summary['stopped'] == 'max_clicks'


def test_every_frame_looked_at_is_logged_with_a_crop(monkeypatch, tmp_path):
    # two clicks (the notice moves after the first), then it is gone
    def script(n, t):
        return None if n >= 2 else _sighting(400 + 300 * n, 300)

    summary, _clicks = _run(monkeypatch, tmp_path, script)
    lines = [json.loads(line) for line in (tmp_path / 'notice.jsonl').read_text().splitlines()]
    assert summary['frames'] == len(lines)
    assert {line['state'] for line in lines} == {sc.CLICK, sc.WAITING, sc.MISSING}
    missing = [line for line in lines if line['state'] == sc.MISSING]
    assert all(line['score'] == 0.2 for line in missing)     # the score is logged under the threshold too
    left, top = sb.NOTICE_PAD[:2]
    assert all(line['crop_at'] == [700 - 84 - left, 300 - 72 - top] for line in missing if line['crop'])
    on_disk = sorted(path.name for path in tmp_path.glob('notice_*.png'))
    assert on_disk and on_disk == sorted(line['crop'] for line in lines if line['crop'])
    assert summary['crops'] == len(on_disk)
    clicked = [json.loads(line) for line in (tmp_path / 'clicks.jsonl').read_text().splitlines()]
    for click in clicked:
        assert {'cursor_before', 'cursor_after', 'click_took_s', 'crop_at'} <= set(click)
        assert lines[click['frame']]['state'] == sc.CLICK
        assert (tmp_path / f"click{click['n']:02d}.png").exists()
    first = clicked[0]                                      # its effect: the notice moved 300 px
    assert first['effect'] == 'moved' and first['effect_box'] == [700 - 84, 300 - 72, 168, 144]
    assert lines[first['effect_frame']]['box'] == first['effect_box']
    assert (tmp_path / 'click01_after.png').exists()
    assert summary['started_at'] is not None


def test_the_crops_of_one_notice_are_capped(monkeypatch, tmp_path):
    monkeypatch.setattr(sc, 'NOTICE_CROPS_MAX', 5)
    summary, _clicks = _run(monkeypatch, tmp_path, lambda n, t: None if n >= 1 else _sighting(400, 300))
    assert summary['crops'] == len(list(tmp_path.glob('notice_*.png'))) == 5
    assert summary['frames'] > 5


def test_a_short_drop_out_is_not_gone(monkeypatch, tmp_path):
    # hidden for half a second (damage numbers over the text), back, and really gone from 3 s on
    def script(n, t):
        hidden = 0.3 <= t < 0.8 or t >= 3.0
        return None if hidden else _sighting(400, 300)

    summary, _clicks = _run(monkeypatch, tmp_path, script)
    assert summary['stopped'] == 'gone' and summary['runs'] == 1
    assert summary['gone_after_s'] >= 2.9 + sc.GONE_S


def test_a_second_run_keeps_the_gap_and_the_limits(monkeypatch, tmp_path):
    monkeypatch.setattr(sc, 'GONE_S', 0.2)                  # "gone" before the click gap is over
    monkeypatch.setattr(sc, 'OWED_FIRST_S', 0.0)            # ... also with a click made (no long search here)
    monkeypatch.setattr(sc, 'OWED_LAST_S', 0.0)

    def script(n, t):
        return None if 0.1 <= t < 0.4 or t >= 5.0 else _sighting(400, 300)

    clicker, clock, clicks = _clicker(monkeypatch, tmp_path, script)
    assert clicker.run()['stopped'] == 'gone' and len(clicks) == 1
    assert clock.t < clicks[0][0] + sc.MIN_CLICK_GAP_S       # the notice is back before the gap is over
    summary = clicker.run()
    assert summary['runs'] == 2 and summary['clicks'] == len(clicks) >= 2
    assert clicks[1][0] - clicks[0][0] >= sc.MIN_CLICK_GAP_S
    clock.t = sc.MAX_RUN_S + 5.0
    assert clicker.run()['stopped'] == 'timeout'             # the 60 s count over the whole notice
    clicker.finish_writing()


# --- mouse ownership -------------------------------------------------------------

def test_only_the_owner_thread_moves_the_mouse(monkeypatch):
    import src.common.vkeys as vk
    from src.common import ui_interfaces as ui

    moves = []
    monkeypatch.setattr(vk.interception, 'move_to', lambda x, y: moves.append((x, y)))
    monkeypatch.setattr(config, 'cursor_owner', threading.get_ident())
    vk.mouse_move_to(1, 2)                                  # the owner: allowed
    other = threading.Thread(target=lambda: (vk.mouse_move_to(3, 4),
                                             moves.append(('safe', ui.CursorSafety.move_cursor_safe()))))
    other.start()
    other.join()
    assert moves == [(1, 2), ('safe', False)]


def test_black_screen_wait_stops_when_aborted(monkeypatch):
    from src.modules import notifier as notifier_mod

    class Black:
        frame = np.zeros((768, 1366, 3), np.uint8)
    monkeypatch.setattr(config, 'capture', Black(), raising=False)
    assert notifier_mod.wait_black_screen(timeout=5, abort=lambda: True) is False


def test_other_threads_cannot_press_keys_while_the_mouse_is_owned(monkeypatch):
    import src.common.vkeys as vk

    pressed = []
    monkeypatch.setattr(vk.interception, 'key_down', lambda key: pressed.append(key))
    monkeypatch.setattr(config, 'cursor_owner', threading.get_ident())
    other = threading.Thread(target=lambda: vk.key_down('left'))
    other.start()
    other.join()
    vk.key_down('left')                                     # the owner may still
    assert pressed == ['left']


def test_a_stalled_capture_is_never_clicked(monkeypatch, tmp_path):
    clock, clicks = _Clock(), []
    frozen = np.zeros((768, 1366, 3), np.uint8)

    class Stalled:
        window = {'left': 0, 'top': 0}
        frame = frozen                                      # the same image forever
    monkeypatch.setattr(config, 'capture', Stalled(), raising=False)
    monkeypatch.setattr(sc.time, 'sleep', clock.sleep)
    monkeypatch.setattr(sc, 'release_all_keys', lambda: None)
    _track_with(monkeypatch, lambda frame: _sighting(400, 300))
    summary = sc.StarburstClicker(log_dir=str(tmp_path), click=lambda xy: clicks.append(xy), clock=clock).run()
    assert len(clicks) == 1                                 # the first (new) frame only, never the stale one again
    assert summary['stopped'] == 'timeout'


# --- the notifier at a notice ------------------------------------------------------

class _Mixer:
    """An AudioPlayer that only notes what it was asked."""

    def __init__(self, events):
        self._events = events

    def load(self, path):
        pass

    def set_volume(self, volume):
        pass

    def play(self, loops=0):
        self._events.append('siren on')

    def stop(self):
        self._events.append('siren off')


_FRAME = np.full((768, 1366, 3), 90, np.uint8)


class _Notice:
    """A Notifier that has just seen the notice; what it does is noted in ``events``."""

    def __init__(self, monkeypatch, tmp_path, followed_by=((None, None, None),)):
        self.mod = importlib.import_module('src.modules.notifier')
        self.events, self.watched, self.tilts, self.parked = [], [], [], []
        self.sms_sent, self.before_saved = threading.Event(), threading.Event()
        self.stop_recording = None
        fake = self.fake = self.mod.Notifier.__new__(self.mod.Notifier)
        fake._starburst_detector = SimpleNamespace(update=lambda frame: True, last=_sighting(648, 438))
        fake._recent_frames = deque([(1.0, 0.99, _FRAME), (1.05, 1.04, _FRAME)])
        fake.mixer = _Mixer(self.events)
        follow = list(followed_by)
        monkeypatch.setattr(config, 'cursor_owner', None, raising=False)
        monkeypatch.setattr(self.mod, 'release_all_keys', lambda: None)
        monkeypatch.setattr(self.mod, 'mouse_move_to', self._note_parked)
        monkeypatch.setattr(config, 'capture', _Capture(), raising=False)
        monkeypatch.setattr(self.mod.config.state_manager, 'set_state',
                            lambda state: self.events.append(('state', state)) if self.note_states else None)
        monkeypatch.setattr(self.mod.debug_shots, 'save', lambda *a, **k: None)
        monkeypatch.setattr(self.mod.debug_shots, 'new_minigame_session', lambda family: str(tmp_path))
        monkeypatch.setattr(self.mod, '_freeze_evidence', lambda reason: None)
        monkeypatch.setattr(self.mod, 'notify_number', lambda message: self.sms_sent.set())
        monkeypatch.setattr(self.mod, '_save_notice_evidence', self._note_evidence)
        monkeypatch.setattr(fake, '_record_starburst', self._note_recording, raising=False)
        monkeypatch.setattr(fake, '_watch_after_starburst',
                            lambda may_return: self.watched.append(may_return) or follow.pop(0),
                            raising=False)
        monkeypatch.setattr(fake, '_after_starburst',
                            lambda opened, resume, stop: self.events.append(('hand over', opened[0])),
                            raising=False)
        monkeypatch.setattr(fake, '_alert', self._waits_for_a_key, raising=False)

    def clicker(self, monkeypatch, stopped=('gone',)):
        """Replace the clicker: each run notes itself and stops for the next reason of STOPPED."""
        reasons, events, events_tilt = list(stopped), self.events, self.tilts

        notice = self

        class Clicker:
            def __init__(self, log_dir, tilt=0.0, seen=None, interrupted=None):
                self.log_dir = log_dir
                events_tilt.append(tilt)
                notice.seen, notice.interrupted = seen, interrupted

            def run(self):
                events.append(('clicking', config.cursor_owner == threading.get_ident()))
                return {'clicks': 5, 'registered': 5, 'stopped': reasons.pop(0)}
        monkeypatch.setattr(self.mod, 'StarburstClicker', Clicker)

    note_states = False

    def _note_parked(self, x, y):
        self.parked.append(((x, y), config.cursor_owner == threading.get_ident(), len(self.watched)))

    def _note_recording(self, session, stop):
        self.stop_recording = stop
        self.events.append('recording')

    def _note_evidence(self, session, frame, before, detection):
        self.evidence_thread = threading.get_ident()
        self.events.append(('evidence', len(before)))
        self.before_saved.set()

    @staticmethod
    def _waits_for_a_key(*args, **kwargs):
        raise AssertionError('_alert waits for the Start/stop key: the notice would run out unclicked')


def test_the_notice_is_clicked_without_waiting_for_a_key(monkeypatch, tmp_path):
    # Maple 2026-12-08: the siren call waited for Start/stop, so the 60 s notice was never clicked.
    notice = _Notice(monkeypatch, tmp_path)
    notice.clicker(monkeypatch)

    assert notice.fake._handle_starburst(_FRAME) is True

    assert notice.before_saved.wait(2.0)
    main = [e for e in notice.events if e != ('evidence', 2)]
    assert main == ['siren on', 'recording', ('clicking', True), 'siren off', ('hand over', None)]
    assert config.cursor_owner is None
    assert notice.sms_sent.wait(2.0)                         # the SMS still goes out, off this thread


def test_the_evidence_is_written_by_another_thread(monkeypatch, tmp_path):
    # the detection frame, the rolling buffer and the frames before: none of it may hold up a click
    notice = _Notice(monkeypatch, tmp_path)
    notice.clicker(monkeypatch)
    notice.fake._handle_starburst(_FRAME)
    assert notice.before_saved.wait(2.0)
    assert notice.evidence_thread != threading.get_ident()


def test_without_a_round_folder_the_notice_is_still_clicked(monkeypatch, tmp_path):
    notice = _Notice(monkeypatch, tmp_path)
    notice.clicker(monkeypatch)

    def disk_full(family):
        raise OSError('disk full')
    monkeypatch.setattr(notice.mod.debug_shots, 'new_minigame_session', disk_full)

    assert notice.fake._handle_starburst(_FRAME) is True
    assert ('clicking', True) in notice.events


def test_a_notice_that_comes_back_is_clicked_again(monkeypatch, tmp_path):
    back = ('notice', _FRAME, None)
    notice = _Notice(monkeypatch, tmp_path, followed_by=[back, ('variant', _FRAME, 'figure')])
    notice.clicker(monkeypatch, stopped=['gone', 'gone'])

    notice.fake._handle_starburst(_FRAME)

    main = [e for e in notice.events if e != ('evidence', 2)]
    assert main == ['siren on', 'recording', ('clicking', True), ('clicking', True), 'siren off',
                    ('hand over', 'variant')]
    assert notice.watched == [True, True]


def test_a_clicker_that_gave_up_is_not_sent_back(monkeypatch, tmp_path):
    notice = _Notice(monkeypatch, tmp_path)
    notice.clicker(monkeypatch, stopped=['max_clicks'])
    notice.fake._handle_starburst(_FRAME)
    assert notice.watched == [False]                         # the notice on screen is not "back"


def test_a_failing_clicker_gives_the_mouse_back_and_stops_the_siren(monkeypatch, tmp_path):
    notice = _Notice(monkeypatch, tmp_path)

    class Clicker:
        def __init__(self, log_dir, **kwargs):
            pass

        def run(self):
            raise RuntimeError('capture gone')
    monkeypatch.setattr(notice.mod, 'StarburstClicker', Clicker)

    with pytest.raises(RuntimeError):
        notice.fake._handle_starburst(_FRAME)

    assert [e for e in notice.events if e != ('evidence', 2)][-1] == 'siren off'
    assert config.cursor_owner is None


def test_a_dead_sound_device_does_not_stop_the_clicks(monkeypatch, tmp_path):
    notice = _Notice(monkeypatch, tmp_path)
    notice.clicker(monkeypatch)

    def no_device(loops=0):
        raise OSError('no audio device')
    monkeypatch.setattr(notice.fake.mixer, 'play', no_device)

    assert notice.fake._handle_starburst(_FRAME) is True
    assert ('clicking', True) in notice.events


# --- what follows the clicks --------------------------------------------------------

def _follower(monkeypatch):
    """A Notifier for the hand-over: no detector sees anything unless a test says so."""
    notifier_mod = importlib.import_module('src.modules.notifier')
    fake = notifier_mod.Notifier.__new__(notifier_mod.Notifier)
    nothing = SimpleNamespace(update=lambda frame: False)
    fake._captcha_detector, fake._jail_detector = nothing, nothing
    fake._variant_detector = SimpleNamespace(update=lambda frame: None)
    fake._starburst_detector = SimpleNamespace(update=lambda frame: True)
    fake.room_change_threshold = 0.9
    fake.STARBURST_FOLLOW_S = 0.2
    states = []
    monkeypatch.setattr(config, 'capture', SimpleNamespace(frame=_FRAME), raising=False)
    monkeypatch.setattr(notifier_mod.config.state_manager, 'set_state',
                        lambda state: states.append(state.value))
    return notifier_mod, fake, states


class _NewFrames:
    """A capture with a new image on every read."""

    @property
    def frame(self):
        return _FRAME.copy()


def test_the_watch_sees_the_notice_again_only_when_it_may(monkeypatch):
    _mod, fake, _states = _follower(monkeypatch)
    monkeypatch.setattr(config, 'capture', _NewFrames(), raising=False)
    assert fake._watch_after_starburst(may_return=True)[0] == fake.NOTICE_BACK
    assert fake._watch_after_starburst(may_return=False) == (None, None, None)


def test_one_frame_that_looks_like_the_notice_is_not_the_notice_back(monkeypatch):
    _mod, fake, _states = _follower(monkeypatch)
    monkeypatch.setattr(config, 'capture', _NewFrames(), raising=False)
    looks = iter([True])                                    # one frame (a window opening), never again
    fake._starburst_detector = SimpleNamespace(update=lambda frame: next(looks, False))
    assert fake._watch_after_starburst(may_return=True) == (None, None, None)


def test_the_full_screen_recording_stops_when_a_minigame_takes_over(monkeypatch):
    _mod, fake, _states = _follower(monkeypatch)
    took_over = []
    monkeypatch.setattr(fake, '_on_variant', lambda family, frame, resume=None: took_over.append(family),
                        raising=False)
    stop = threading.Event()
    fake._after_starburst((fake.VARIANT, _FRAME, 'figure'), True, stop)
    assert took_over == ['figure'] and stop.is_set()


def test_the_full_screen_recording_runs_on_when_nothing_opened(monkeypatch, on_farming_map):
    _mod, fake, states = _follower(monkeypatch)
    stop = threading.Event()
    fake._after_starburst((None, None, None), True, stop)
    assert not stop.is_set()
    assert states == ['Enabled']                             # and the bot farms again


def test_the_recording_ends_early_once_told(monkeypatch, tmp_path):
    from src.modules import burst_recorder as br
    monkeypatch.setattr(config, 'capture', _NewFrames(), raising=False)
    stop = threading.Event()
    stop.set()
    recorder = br.BurstRecorder(root=str(tmp_path))
    saved = recorder.run('starburst', until=time.perf_counter() + 30.0, full_frame=True, stop=stop)
    assert saved == 0 and (tmp_path / 'frames.jsonl').exists()


def test_the_evidence_of_a_notice_is_written_with_its_times(monkeypatch, tmp_path):
    notifier_mod = importlib.import_module('src.modules.notifier')
    kept = []
    monkeypatch.setattr(notifier_mod.debug_shots, 'save',
                        lambda category, label, frame: kept.append(category))
    monkeypatch.setattr(notifier_mod, '_freeze_evidence', kept.append)
    detection = {'detected_at': 10.0, 'score': 0.85, 'box': [564, 366, 168, 144], 'resume': True}
    before = [(9.5, 9.49, _FRAME), (9.9, 9.89, _FRAME)]

    notifier_mod._save_notice_evidence(str(tmp_path), _FRAME, before, detection)

    lines = [json.loads(line) for line in (tmp_path / 'before.jsonl').read_text().splitlines()]
    assert [line['s_before_detection'] for line in lines] == [0.5, 0.1]
    assert [line['captured_at'] for line in lines] == [9.49, 9.89]
    assert all((tmp_path / line['file']).exists() for line in lines)
    assert (tmp_path / 'detected.png').exists()
    assert json.loads((tmp_path / 'detection.json').read_text())['detected_at'] == 10.0
    assert kept == ['starburst', 'lie_starburst']           # the debug shot and the rolling buffer, as before


# --- near misses while farming ------------------------------------------------------

def _near_miss(monkeypatch, score, text=-0.78):
    notifier_mod = importlib.import_module('src.modules.notifier')
    fake = notifier_mod.Notifier.__new__(notifier_mod.Notifier)
    fake._starburst_detector = SimpleNamespace(update=lambda frame: False,
                                               best=_sighting(400, 300, score=score))
    saved = []
    monkeypatch.setattr(notifier_mod.debug_shots, 'save',
                        lambda category, label, frame, **k: saved.append((category, label, frame.shape[:2])))
    monkeypatch.setattr(notifier_mod, 'text_score', lambda frame, found: text)
    return fake, saved


def test_a_near_miss_keeps_a_crop_of_the_match(monkeypatch):
    fake, saved = _near_miss(monkeypatch, 0.52)
    assert fake._handle_starburst(_FRAME) is False
    left, top, right, bottom = sb.NOTICE_PAD
    assert saved == [('starburst_near', 'score052_x0400_y0300_text-078', (144 + top + bottom, 168 + left + right))]


def test_a_near_miss_that_cannot_be_scored_is_kept_without_a_text_score(monkeypatch):
    fake, saved = _near_miss(monkeypatch, 0.52, text=None)
    fake._handle_starburst(_FRAME)
    assert [label for _category, label, _shape in saved] == ['score052_x0400_y0300']


# --- the text check at a confirmed sighting -----------------------------------------

def _text_check(monkeypatch, tmp_path, text, refuses):
    """A notifier at a confirmed sighting whose text scores TEXT, the setting REFUSES; (notice, crops kept, resets)."""
    notice = _Notice(monkeypatch, tmp_path)
    notice.clicker(monkeypatch)
    crops, resets = [], []
    notice.fake._starburst_detector.reset = lambda: resets.append(True)
    monkeypatch.setattr(notice.mod, 'text_score', lambda frame, found: text)
    monkeypatch.setattr(notice.mod, 'check_refuses', lambda: refuses)
    monkeypatch.setattr(notice.mod.debug_shots, 'save',
                        lambda category, label, frame, **k: crops.append((category, label)))
    return notice, crops, resets


def test_other_text_is_only_recorded_while_the_setting_is_off(monkeypatch, tmp_path, capsys):
    notice, crops, resets = _text_check(monkeypatch, tmp_path, text=-0.8, refuses=False)

    assert notice.fake._handle_starburst(_FRAME) is True            # taken for the notice, as before

    assert ('clicking', True) in notice.events and resets == []
    assert crops == [('starburst_other_text', 'score080_x0648_y0438_text-080')]
    assert 'the check only records' in capsys.readouterr().out


def test_other_text_is_ignored_with_the_setting(monkeypatch, tmp_path, capsys):
    notice, crops, resets = _text_check(monkeypatch, tmp_path, text=-0.8, refuses=True)

    assert notice.fake._handle_starburst(_FRAME) is False

    assert notice.events == [] and resets == [True]                 # no siren, no stop, no click
    assert crops == [('starburst_other_text', 'score080_x0648_y0438_text-080')]
    assert 'ignored' in capsys.readouterr().out
    assert notice.fake._handle_starburst(_FRAME) is False           # again at once: refused, not logged twice
    assert len(crops) == 1 and resets == [True, True]


@pytest.mark.parametrize('text', [0.9, -0.3, None])
def test_the_notices_text_is_clicked_whatever_the_setting(monkeypatch, tmp_path, text):
    notice, crops, resets = _text_check(monkeypatch, tmp_path, text=text, refuses=True)

    assert notice.fake._handle_starburst(_FRAME) is True            # at the bar, over it, or not told: the notice

    assert ('clicking', True) in notice.events and crops == [] and resets == []


def test_the_text_score_is_kept_with_the_detection(monkeypatch, tmp_path, capsys):
    notice, _crops, _resets = _text_check(monkeypatch, tmp_path, text=0.934, refuses=False)
    kept, written = [], threading.Event()
    monkeypatch.setattr(notice.mod, '_save_notice_evidence',
                        lambda session, frame, before, detection: (kept.append(detection), written.set()))

    notice.fake._handle_starburst(_FRAME)

    assert written.wait(2.0) and kept[0]['text'] == 0.934
    assert 'text=+0.93' in capsys.readouterr().out


def test_the_menu_is_closed_before_the_text_is_looked_at(monkeypatch, tmp_path):
    # the menu's text is other text; were the text check first, the menu would stay open
    notice, crops, _resets = _text_check(monkeypatch, tmp_path, text=-0.8, refuses=True)
    notice.fake._menu_not_notice = lambda frame: True

    assert notice.fake._handle_starburst(_FRAME) is True

    assert crops == [] and notice.events == []


def test_near_misses_are_kept_at_most_once_in_a_while(monkeypatch):
    fake, saved = _near_miss(monkeypatch, 0.55)
    fake._handle_starburst(_FRAME)
    fake._handle_starburst(_FRAME)
    assert len(saved) == 1
    fake._near_miss_at -= fake.NEAR_MISS_EVERY_S
    fake._handle_starburst(_FRAME)
    assert len(saved) == 2


def test_an_ordinary_frame_is_not_a_near_miss(monkeypatch):
    fake, saved = _near_miss(monkeypatch, 0.43)             # the best any frame without a notice has scored
    fake._handle_starburst(_FRAME)
    assert saved == []


# --- 2026-12-09: a turned notice, the game MENU taken for a notice, the cursor left on the captcha ---

def test_the_clicker_is_told_the_tilt_the_notice_was_seen_at(monkeypatch, tmp_path):
    notice = _Notice(monkeypatch, tmp_path)
    notice.fake._starburst_detector.last = sb.Starburst(score=0.6, box=(564, 366, 168, 144),
                                                        centre=(648, 438), angle=12.0)
    notice.clicker(monkeypatch)
    assert notice.fake._handle_starburst(_FRAME) is True
    assert notice.tilts == [12.0]


def test_the_clicker_follows_and_logs_a_turned_notice(monkeypatch, tmp_path):
    turned = sb.Starburst(score=0.6, box=(316, 228, 168, 144), centre=(400, 300), angle=12.0)
    summary, clicks = _run(monkeypatch, tmp_path, lambda n, t: None if n >= 1 else turned)
    assert summary['clicks'] == 1 and clicks[0][1] == (500, 350)       # the centre, plus the client's origin
    click_line = json.loads((tmp_path / 'clicks.jsonl').read_text().splitlines()[0])
    frame_line = json.loads((tmp_path / 'notice.jsonl').read_text().splitlines()[0])
    assert click_line['angle'] == 12.0 and frame_line['angle'] == 12.0
    assert sc.StarburstClicker(log_dir=str(tmp_path), tilt=12.0)._tracker.tilt == 12.0


def test_the_cursor_leaves_the_notice_spot_as_soon_as_the_clicks_are_done(monkeypatch, tmp_path):
    # Maple 2026-12-09: the captcha's strip opened under the last click and the cursor hid a letter
    notice = _Notice(monkeypatch, tmp_path)
    notice.clicker(monkeypatch)
    notice.fake._handle_starburst(_FRAME)
    corner = notice.mod.CursorSafety.get_safe_position(notice.fake.STARBURST_PARK)
    assert notice.parked == [(tuple(corner), True, 0)]      # while the mouse is ours, before the watch


def _menu_clicks(monkeypatch):
    """The clicks the popup controller would make (screen px), without a mouse."""
    popups = importlib.import_module('src.game.login_popups')
    clicks = []
    monkeypatch.setattr(popups, 'operational_click', lambda position, **k: clicks.append(tuple(position)))
    return clicks


def test_the_game_menu_is_closed_and_not_treated_as_a_notice(monkeypatch, tmp_path):
    # Maple 2026-12-08, four times: the MENU scored 0.57-0.60; bot stopped, siren, a click on an entry
    notice = _Notice(monkeypatch, tmp_path)
    notice.note_states = True
    notice.clicker(monkeypatch)
    resets = []
    notice.fake._starburst_detector.reset = lambda: resets.append(True)
    clicks = _menu_clicks(monkeypatch)
    menu = cv2.imread(str(FIX / 'starburst_neg_game_menu.jpg'))

    assert notice.fake._handle_starburst(menu) is True

    assert len(clicks) == 1
    x, y = clicks[0][0] - _Capture.window['left'], clicks[0][1] - _Capture.window['top']
    assert 1150 <= x <= 1176 and 44 <= y <= 68               # the MENU's X button
    assert notice.events == [] and notice.tilts == [] and notice.parked == []   # no stop, siren, clicker
    assert resets == [True]
    assert not notice.sms_sent.is_set()


@pytest.mark.parametrize('name', POSITIVES + TILTED)
def test_a_real_notice_is_never_taken_for_the_menu(monkeypatch, name):
    popups = importlib.import_module('src.game.login_popups')
    monkeypatch.setattr(config, 'capture', _Capture(), raising=False)
    clicks = _menu_clicks(monkeypatch)
    assert popups.login_popups.close_menu(cv2.imread(str(FIX / name))) is False
    assert clicks == []


def test_the_menu_check_looks_at_this_frame_not_at_a_cached_one(monkeypatch):
    # the menu check makes its own grayscale: even a wrong one in utils' cache must not reach it
    popups = importlib.import_module('src.game.login_popups')
    utils = importlib.import_module('src.common.utils')
    monkeypatch.setattr(config, 'capture', _Capture(), raising=False)
    clicks = _menu_clicks(monkeypatch)
    notice = cv2.imread(str(FIX / 'starburst_green.jpg'))
    menu_gray = cv2.cvtColor(cv2.imread(str(FIX / 'starburst_neg_game_menu.jpg')), cv2.COLOR_BGR2GRAY)
    monkeypatch.setitem(utils._gray_cache, 'last', (notice, menu_gray))
    assert popups.login_popups.close_menu(notice) is False
    assert clicks == []


def test_a_turned_near_miss_is_kept_with_its_tilt(monkeypatch):
    fake, saved = _near_miss(monkeypatch, 0.30)
    fake._starburst_detector.best_tilted = sb.Starburst(score=0.47, box=(316, 228, 168, 144),
                                                        centre=(400, 300), angle=12.0)
    fake._handle_starburst(_FRAME)
    assert [label for _category, label, _shape in saved] == ['score047_x0400_y0300_tilt+12_text-078']


def test_an_ordinary_turned_match_is_not_a_near_miss(monkeypatch):
    fake, saved = _near_miss(monkeypatch, 0.30)
    fake._starburst_detector.best_tilted = sb.Starburst(score=0.44, box=(316, 228, 168, 144),
                                                        centre=(400, 300), angle=-6.0)
    fake._handle_starburst(_FRAME)
    assert saved == []


def test_a_failing_menu_check_never_keeps_a_notice_from_being_clicked(monkeypatch, tmp_path):
    notice = _Notice(monkeypatch, tmp_path)
    notice.clicker(monkeypatch)
    popups = importlib.import_module('src.game.login_popups')

    def broken(frame):
        raise RuntimeError('no window')
    monkeypatch.setattr(popups.login_popups, 'close_menu', broken)
    assert notice.fake._handle_starburst(_FRAME) is True
    assert ('clicking', True) in notice.events


def test_a_failing_cursor_park_does_not_lose_the_hand_over(monkeypatch, tmp_path):
    notice = _Notice(monkeypatch, tmp_path)
    notice.clicker(monkeypatch)

    def broken(x, y):
        raise OSError('driver gone')
    monkeypatch.setattr(notice.mod, 'mouse_move_to', broken)
    assert notice.fake._handle_starburst(_FRAME) is True
    assert notice.events[-1] == ('hand over', None)


# --- a notice that scores under the bar: held, and followed after a click (Maple2 2026-12-13) ----

def _matches_at(monkeypatch, where, lines=1.0):
    """best_match answers WHERE() -> (x, y, score) for the upright frame, nothing much at any tilt.

    LINES: what lines_present says of any match (the frames here are black).
    """
    def best_match(frame, tilt=0.0):
        if tilt:
            return sb.Starburst(score=0.2, box=(0, 0, 168, 144), centre=(84, 72), angle=float(tilt))
        x, y, score = where()
        return _sighting(x, y, score)
    monkeypatch.setattr(sb, 'best_match', best_match)
    monkeypatch.setattr(sb, 'lines_present', lambda frame, found: lines)


def _follow(monkeypatch, sightings, tracker, every_s=0.06):
    """Feed SIGHTINGS [(x, y, score)] to TRACKER one frame apart; the list of found flags."""
    feed = iter(sightings)
    _matches_at(monkeypatch, lambda: next(feed))
    return [tracker.find(_FRAME, now=k * every_s)[1] for k in range(len(sightings))]


def _drifting(x, y, score, frames=12):
    """A match that wanders a few px a frame, down and to the right, as the notice does."""
    return [(x + 3 * k, y + 2 * k, score) for k in range(frames)]


def test_a_notice_just_seen_is_held_under_the_bar_near_its_place(monkeypatch):
    seen = _sighting(400, 300)
    assert _follow(monkeypatch, [(410, 305, 0.52)], sb.NoticeTracker(seen=seen)) == [True]
    assert _follow(monkeypatch, [(410, 305, sb.HOLD_MIN - 0.01)], sb.NoticeTracker(seen=seen)) == [False]
    assert _follow(monkeypatch, [(400 + sb.HOLD_PX + 5, 300, 0.52)], sb.NoticeTracker(seen=seen)) == [False]
    assert _follow(monkeypatch, [(410, 305, 0.52)], sb.NoticeTracker()) == [False]       # never seen: no hold


def test_the_hold_follows_the_notice_as_it_drifts(monkeypatch):
    tracker = sb.NoticeTracker(seen=_sighting(400, 300))
    drift = [(400 + 25 * k, 300, 0.50) for k in range(1, 5)]        # 100 px in all, 25 px a frame
    assert _follow(monkeypatch, drift, tracker) == [True] * 4


def test_a_chain_of_low_matches_cannot_wander_off(monkeypatch):
    # each step is small, but the notice was last seen for sure at (400, 300)
    tracker = sb.NoticeTracker(seen=_sighting(400, 300))
    walk = [(400 + 35 * k, 300, 0.50) for k in range(1, 8)]
    found = _follow(monkeypatch, walk, tracker)
    assert found[:3] == [True] * 3 and not any(found[4:])
    reach = max(400 + 35 * (k + 1) for k, ok in enumerate(found) if ok) - 400
    assert reach <= sb.HOLD_REACH_PX


def test_a_sure_sighting_moves_the_anchor(monkeypatch):
    tracker = sb.NoticeTracker(seen=_sighting(400, 300))
    steps = [(430, 300, 0.50), (460, 300, 0.50), (490, 300, 0.80), (520, 300, 0.50), (550, 300, 0.50),
             (580, 300, 0.50)]
    assert _follow(monkeypatch, steps, tracker) == [True] * 6       # 180 px from the start, 90 from the 0.80


def test_a_look_at_another_tilt_does_not_break_the_low_track(monkeypatch):
    # while a low match drifts upright, something scores like a notice at a swept tilt for one frame
    upright = iter(_drifting(700, 200, 0.40, frames=40))
    calls = {'n': 0}

    def best_match(frame, tilt=0.0):
        if not tilt:
            return _sighting(*next(upright))
        calls['n'] += 1
        score = 0.6 if calls['n'] == 4 else 0.2                     # one stray hit, gone on the second look
        return sb.Starburst(score=score, box=(916, 28, 168, 144), centre=(1000, 100), angle=float(tilt))
    monkeypatch.setattr(sb, 'best_match', best_match)
    monkeypatch.setattr(sb, 'lines_present', lambda frame, found: 1.0)
    tracker = sb.NoticeTracker(seen=_sighting(300, 300))
    tracker.clicked((300, 300))
    tracker.jumped()
    found = [tracker.find(_FRAME, now=k * 0.06)[1] for k in range(14)]
    first = found.index(True)
    assert first * 0.06 < sb.TRACK_S + 0.2                          # no restart of the track


def test_a_low_match_is_followed_after_a_click_once_it_has_drifted_for_a_while(monkeypatch):
    tracker = sb.NoticeTracker(seen=_sighting(300, 300))
    tracker.clicked((300, 300))
    tracker.jumped()
    found = _follow(monkeypatch, _drifting(700, 200, 0.40), tracker)
    first = found.index(True)
    assert first * 0.06 >= sb.TRACK_S and first + 1 >= sb.TRACK_FRAMES
    assert all(found[first:])                                       # then held, still at 0.40


def test_a_drifting_match_without_all_the_text_lines_is_not_followed(monkeypatch):
    # the COMBO counter wobbles like the notice and scored 0.38 (Maple 2026-12-08), but it is one line
    feed = iter(_drifting(700, 200, 0.40, frames=30))
    _matches_at(monkeypatch, lambda: next(feed), lines=sb.LINE_MIN - 0.05)
    tracker = sb.NoticeTracker(seen=_sighting(300, 300))
    tracker.clicked((300, 300))
    tracker.jumped()
    assert not any(tracker.find(_FRAME, now=k * 0.06)[1] for k in range(30))


@pytest.mark.parametrize('name', POSITIVES + TILTED)
def test_every_text_line_of_a_real_notice_is_there(name):
    frame = cv2.imread(str(FIX / name))
    found = sb.best_match(frame, TILT_SEEN if name in TILTED else 0.0)
    assert sb.lines_present(frame, found) >= 0.85


@pytest.mark.parametrize('name', ['starburst_neg_effects1.jpg', 'starburst_neg_effects2.jpg',
                                  'starburst_neg_effects3.jpg', 'starburst_neg_jail.jpg',
                                  'starburst_combo_counter.jpg'])
def test_what_else_scores_like_a_dim_notice_lacks_a_line(name):
    frame = cv2.imread(str(FIX / name))
    assert _edge_picture_score(frame) >= sb.TRACK_MIN               # on edges: as good as the notice over monsters
    found = sb.best_match(frame)
    # on strokes one of them (skill effects) falls under the bar; the others still lack a line
    assert found.score < sb.TRACK_MIN or sb.lines_present(frame, found) < sb.LINE_MIN


@pytest.mark.parametrize('name', ['starburst_lost_over_scenery.jpg', 'starburst_lost_over_monsters.jpg'])
def test_the_lost_notice_has_every_line_and_scores_higher_on_strokes(name):
    frame = cv2.imread(str(FIX / name))
    on_edges = _edge_picture_score(frame)
    found = sb.best_match(frame)
    assert on_edges < sb.TILTED_HOLD                                # live: too low to be held on to
    assert found.score >= on_edges + 0.05
    assert sb.lines_present(frame, found) >= sb.LINE_MIN + 0.1


def test_lines_cannot_be_measured_off_the_frame_or_without_a_match():
    frame = cv2.imread(str(FIX / POSITIVES[0]))
    assert sb.lines_present(frame, None) == 0.0
    assert sb.lines_present(frame, _sighting(10, 10)) == 0.0        # the box hangs over the edge


def test_without_a_click_a_low_match_is_never_followed(monkeypatch):
    tracker = sb.NoticeTracker(seen=_sighting(300, 300))
    assert not any(_follow(monkeypatch, _drifting(700, 200, 0.40), tracker))


@pytest.mark.parametrize('sightings', [
    [(700, 200, 0.43)] * 30,                                        # UI text: the same pixel every frame
    [(500 + 6 * k, 152, 0.45) for k in range(30)],                  # scrolling text: along x only
    [(200 + (k * 37) % 9 * 110, 150 + (k * 53) % 5 * 90, 0.45) for k in range(30)],   # here and there
    _drifting(330, 320, 0.45, frames=8),                            # what stayed at the clicked spot
    _drifting(700, 200, sb.TRACK_MIN - 0.02, frames=30),            # too weak
])
def test_what_does_not_move_like_the_notice_is_not_followed(monkeypatch, sightings):
    tracker = sb.NoticeTracker(seen=_sighting(300, 300))
    tracker.clicked((300, 300))
    tracker.jumped()
    assert not any(_follow(monkeypatch, sightings, tracker))


def test_the_lost_notice_of_2026_12_13_is_held_and_followed(monkeypatch):
    # the live scores and places of the round that ended in the jail (notice.jsonl of that round)
    log = (FIX / 'starburst_lost_20261213_notice.jsonl').read_text()
    rows = [json.loads(line) for line in log.splitlines()]
    feed = iter(rows)

    def best_match(frame, tilt=0.0):
        if tilt:
            return sb.Starburst(score=0.2, box=(0, 0, 168, 144), centre=(84, 72), angle=float(tilt))
        row = next(feed)
        x, y, w, h = row['box']
        return sb.Starburst(score=row['score'], box=(x, y, w, h), centre=(x + w // 2, y + h // 2))
    monkeypatch.setattr(sb, 'best_match', best_match)
    monkeypatch.setattr(sb, 'lines_present', lambda frame, found: 0.4)    # as measured on that round's frames
    tracker = sb.NoticeTracker(seen=_sighting(322, 334, 0.585))     # where the detector confirmed it
    found = {}
    for row in rows:
        if row['state'] == 'click':                                 # the one click the bot made
            tracker.clicked((row['box'][0] + 84, row['box'][1] + 72))
        found[row['i']] = tracker.find(_FRAME, now=row['t'])[1]
    assert all(found[i] for i in range(19))                         # 0.52-0.57 at its place: held, not "gone"
    after_jump = [i for i in range(24, 38) if found[i]]             # 0.39-0.45 over the monsters
    assert after_jump and rows[after_jump[0]]['t'] - rows[24]['t'] <= 0.7
    assert all(found[i] for i in range(after_jump[0], 38))


def _low_after_jumps(spots, low=0.40):
    """A clicker script: the notice at SPOTS[n] after n clicks; low and drifting after a jump."""
    def script(n, t):
        if n >= len(spots):
            return None
        x, y = spots[n]
        if n == 0:
            return (x, y, 0.8)
        return (x + int(20 * t) % 40, y + int(12 * t) % 24, low)
    return script


def _real_clicker(monkeypatch, tmp_path, script, **kwargs):
    """A clicker on the real tracker: the best match is where SCRIPT(clicks so far, time) says."""
    clock, clicks = _Clock(), []
    monkeypatch.setattr(config, 'capture', _Capture(), raising=False)
    monkeypatch.setattr(sc.time, 'sleep', clock.sleep)
    monkeypatch.setattr(sc, '_text_change', lambda *a: 0.0)
    monkeypatch.setattr(sc, 'release_all_keys', lambda: None)
    _matches_at(monkeypatch, lambda: script(len(clicks), clock.t) or (84, 72, 0.2))
    clicker = sc.StarburstClicker(log_dir=str(tmp_path), click=lambda xy: clicks.append((clock.t, xy)),
                                  clock=clock, **kwargs)
    return clicker, clock, clicks


def test_a_notice_that_scores_low_after_every_jump_gets_all_its_clicks(monkeypatch, tmp_path):
    spots = [(400, 300), (800, 200), (300, 500), (900, 450), (600, 150)]
    clicker, _clock, clicks = _real_clicker(monkeypatch, tmp_path, _low_after_jumps(spots))
    summary = clicker.run()
    clicker.finish_writing()
    assert summary['clicks'] == 5 and summary['registered'] == 5 and summary['stopped'] == 'gone'
    assert clicks[-1][0] < 15                                       # five clicks well inside the countdown
    assert summary['gone_after_s'] - clicks[-1][0] < 3              # all counted: gone is believed quickly


def test_a_click_that_did_not_register_is_not_counted_and_is_made_again(monkeypatch, tmp_path):
    # the first click does nothing (the notice stays); the second moves it; then it goes
    def script(n, t):
        return {0: (400, 300, 0.8), 1: (400, 300, 0.8), 2: (800, 200, 0.8)}.get(n)
    clicker, _clock, clicks = _real_clicker(monkeypatch, tmp_path, script)
    summary = clicker.run()
    clicker.finish_writing()
    assert summary['clicks'] == 3 and summary['registered'] == 2
    assert clicks[1][0] - clicks[0][0] >= sc.CLICK_WAIT_S           # no effect: the full wait, then again
    effects = [line['effect'] for line in clicker.lines]
    assert effects == [None, 'moved', 'left']


def test_a_missed_click_whose_notice_dims_is_not_counted(monkeypatch, tmp_path):
    # the click does nothing; clutter then dims the notice at the same spot to 0.40: it has not left
    def script(n, t):
        if n == 0:
            return (400, 300, 0.8)
        return (402, 301, 0.40) if t < 20 else None
    clicker, _clock, clicks = _real_clicker(monkeypatch, tmp_path, script)
    summary = clicker.run()
    clicker.finish_writing()
    assert clicker.lines[0]['effect'] == 'left'
    assert clicker.lines[0]['effect_after_s'] >= 20                 # counted when it went, not while dim
    assert summary['registered'] == 1


def test_a_jump_is_counted_once_when_the_notice_is_then_found_by_a_low_track(monkeypatch, tmp_path, capsys):
    spots = [(400, 300), (800, 200)]
    clicker, _clock, clicks = _real_clicker(monkeypatch, tmp_path, _low_after_jumps(spots))
    monkeypatch.setattr(sc, 'MAX_CLICKS', 2)
    summary = clicker.run()
    clicker.finish_writing()
    assert clicker.lines[0]['effect'] == 'left'                     # gone from its spot first ...
    assert summary['clicks'] == 2                                   # ... then found by the track and clicked
    assert capsys.readouterr().out.count('click 1 counted') == 1    # the jump is not counted again as "moved"


def test_the_wait_counts_from_the_last_sighting_too(monkeypatch, tmp_path):
    # one click counts at once; the notice is then in sight (far away, unclickable gap) until 20 s
    def script(n, t):
        if n == 0:
            return (400, 300, 0.8)
        return (900, 500, 0.8) if t < 20 and n < 2 else None
    monkeypatch.setattr(sc, 'MAX_CLICKS', 2)
    clicker, _clock, clicks = _real_clicker(monkeypatch, tmp_path, script)
    summary = clicker.run()
    clicker.finish_writing()
    assert summary['stopped'] == 'gone'
    last_seen = clicks[-1][0]
    assert summary['gone_after_s'] >= last_seen + sc.OWED_LAST_S - 1
    assert summary['gone_after_s'] >= sc.OWED_FIRST_S


def test_a_low_sighting_does_not_keep_the_clicks_going_once_something_opened(monkeypatch, tmp_path):
    # after the first click a panel opens where the notice was and matches at 0.50 there
    asked = []

    def script(n, t):
        return (400, 300, 0.8) if n == 0 else (405, 302, 0.50)

    def interrupted(frame):
        asked.append(len(clicks))
        return len(clicks) >= 1
    clicker, _clock, clicks = _real_clicker(monkeypatch, tmp_path, script, interrupted=interrupted)
    summary = clicker.run()
    clicker.finish_writing()
    assert summary['stopped'] == 'opened' and len(clicks) == 1
    assert asked == [1]                                             # never asked while it was seen at 0.8


def test_with_clicks_owed_the_notice_is_not_given_up_for_a_long_time(monkeypatch, tmp_path):
    # one click counts, then nothing anywhere: the countdown may still be running
    def script(n, t):
        return (400, 300, 0.8) if n == 0 else None
    clicker, _clock, clicks = _real_clicker(monkeypatch, tmp_path, script)
    summary = clicker.run()
    clicker.finish_writing()
    assert summary['clicks'] == 1 and summary['registered'] == 1 and summary['stopped'] == 'gone'
    assert summary['gone_after_s'] >= max(sc.OWED_FIRST_S, sc.OWED_LAST_S)
    assert clicker.clicks_owed is True


def test_a_notice_never_clicked_is_given_up_quickly(monkeypatch, tmp_path):
    clicker, _clock, clicks = _real_clicker(monkeypatch, tmp_path, lambda n, t: None)
    summary = clicker.run()
    clicker.finish_writing()
    assert clicks == [] and summary['stopped'] == 'gone' and summary['gone_after_s'] < 3


def test_the_search_ends_at_once_when_something_opens(monkeypatch, tmp_path):
    asked = []

    def script(n, t):
        return (400, 300, 0.8) if n == 0 else None

    def interrupted(frame):
        asked.append(len(clicks))
        return len(asked) >= 5                                      # the captcha panel shows on the 5th look
    clicker, _clock, clicks = _real_clicker(monkeypatch, tmp_path, script, interrupted=interrupted)
    summary = clicker.run()
    clicker.finish_writing()
    assert summary['stopped'] == 'opened' and summary['gone_after_s'] is None
    assert asked == [1] * 5                                         # only asked with the notice out of sight


def test_opened_is_forgotten_before_every_run(monkeypatch, tmp_path):
    notice = _Notice(monkeypatch, tmp_path, followed_by=[(None, None, None)])
    notice.clicker(monkeypatch, stopped=('opened',))
    notice.fake._opened_while_clicking = ('captcha', _FRAME, None)  # left over from an earlier notice
    assert notice.fake._handle_starburst(_FRAME) is True
    assert notice.watched == [False]                                # not handed over: nothing opened now


def test_what_opened_during_the_clicks_is_handed_over_without_another_watch(monkeypatch, tmp_path):
    notice = _Notice(monkeypatch, tmp_path)
    notice.clicker(monkeypatch, stopped=('opened',))
    notice.fake._captcha_detector = SimpleNamespace(update=lambda frame: True)
    stand_in = notice.mod.StarburstClicker

    class AsksFirst(stand_in):
        """Asks whether something opened, as the real clicker does on a frame without the notice."""

        def run(self):
            assert notice.interrupted(_FRAME) is True
            return super().run()
    monkeypatch.setattr(notice.mod, 'StarburstClicker', AsksFirst)
    assert notice.fake._handle_starburst(_FRAME) is True
    assert notice.watched == []                                     # no 15 s watch: it is already known
    assert notice.events[-1] == ('hand over', notice.mod.Notifier.CAPTCHA)
    assert notice.seen is notice.fake._starburst_detector.last      # it starts from the detector's sighting


def test_nothing_opened_means_the_usual_watch(monkeypatch, tmp_path):
    notice = _Notice(monkeypatch, tmp_path)
    notice.clicker(monkeypatch, stopped=('opened',))                # says so, but nothing was noted
    assert notice.fake._handle_starburst(_FRAME) is True
    assert notice.watched == [False]


# --- a dim notice is confirmed by how it behaves (Maple2 2026-12-13: 36 s under the bar) ---------

class _Now:
    def __init__(self):
        self.t = 0.0

    def __call__(self):
        return self.t


def _dim_updates(monkeypatch, sightings, lines=1.0, every_s=0.06, detector=None):
    """Feed SIGHTINGS [(x, y, score)] to a detector one frame apart; (the update results, the detector)."""
    now = _Now()
    feed = iter(sightings)

    def score_frame(frame):
        x, y, score = next(feed)
        return score, (x - 84, y - 72)
    monkeypatch.setattr(sb, 'score_frame', score_frame)
    monkeypatch.setattr(sb, 'best_match', lambda frame, tilt=0.0: _sighting(84, 72, 0.2))   # no tilt scores
    monkeypatch.setattr(sb, 'lines_present', lambda frame, found: lines)
    if detector is None:
        detector = sb.StarburstDetector(clock=now)
    else:
        detector._clock = now                                       # an earlier call's detector, on this clock
    results = []
    for _ in sightings:
        results.append(detector.update(_FRAME))
        now.t += every_s
    return results, detector


def _wandering(x, y, score, frames=30):
    """A match that wanders down and to the right by a couple of px a frame."""
    return [(x + 2 * k, y + 2 * k, score) for k in range(frames)]


def test_a_dim_match_that_behaves_like_the_notice_is_confirmed_after_a_second(monkeypatch):
    results, detector = _dim_updates(monkeypatch, _wandering(330, 330, 0.52))
    first = results.index(True)
    assert sb.DIM_S <= first * 0.06 < sb.DIM_S + 0.2
    assert all(results[first:])                                     # and stays so while it keeps its place
    assert detector.last.score == 0.52 and detector.last.centre[0] > 330


@pytest.mark.parametrize('sightings, lines', [
    ([(500, 224, 0.52)] * 40, 1.0),                                 # the game menu: it does not move
    ([(900 - 12 * k, 224 + (k % 2) * 2, 0.52) for k in range(40)], 1.0),    # a banner: along x, 2 px jitter
    (_wandering(330, 330, 0.52, frames=40), sb.DIM_LINES - 0.05),   # wanders, but a text line is missing
    (_wandering(330, 330, sb.DIM_MIN - 0.02, frames=40), 1.0),      # too weak
    ([(200 + (k * 37) % 9 * 110, 150 + (k * 53) % 5 * 90, 0.52) for k in range(40)], 1.0),   # here and there
    ([(500, 224, 0.50)] * 50 + [(500, 233, 0.50)] * 3, 1.0),        # still for 3 s, then one 9 px step
    ([(330 + 9 * k, 330 + 7 * k, 0.52) for k in range(40)], 1.0),   # text on a panning screen: 190 px/s
    ([(500 + k % 3, 400 - 9 * k, 0.52) for k in range(40)], 1.0),   # damage numbers floating up
])
def test_what_is_not_the_notice_is_never_confirmed_dimly(monkeypatch, sightings, lines):
    results, _detector = _dim_updates(monkeypatch, sightings, lines)
    assert not any(results)


def test_one_frame_hidden_by_an_effect_does_not_start_the_second_over(monkeypatch):
    feed = _wandering(330, 330, 0.52, frames=30)
    feed[8] = (900, 120, 0.50)                                      # something else is the best match once
    feed[12] = (354, 354, 0.30)                                     # and once the notice dips under DIM_MIN
    results, _detector = _dim_updates(monkeypatch, feed)
    first = results.index(True)
    assert first * 0.06 < sb.DIM_S + 0.2


def test_a_dim_notice_that_stops_wandering_is_no_longer_confirmed(monkeypatch):
    feed = _wandering(330, 330, 0.52, frames=25) + [(378, 378, 0.52)] * 40
    results, _detector = _dim_updates(monkeypatch, feed)
    assert results[24] is True
    assert not any(results[-10:])                                   # still for longer than the window


def test_a_dim_confirmation_ends_when_the_match_goes(monkeypatch):
    gone = [(84, 72, 0.2)] * 3
    feed = _wandering(330, 330, 0.52, frames=25) + gone + _wandering(330, 330, 0.52, frames=10)
    results, _detector = _dim_updates(monkeypatch, feed)
    assert results[24] is True and results[25:28] == [False] * 3
    assert not any(results[28:])                                    # back for 0.6 s only: not confirmed again


def test_reset_forgets_a_dim_track(monkeypatch):
    results, detector = _dim_updates(monkeypatch, _wandering(330, 330, 0.52, frames=15))
    assert not any(results)                                         # 0.9 s: nearly there
    detector.reset()
    results, _detector = _dim_updates(monkeypatch, _wandering(360, 360, 0.52, frames=10), detector=detector)
    assert not any(results)


@pytest.mark.parametrize('behind', [None, 'starburst_neg_effects1.jpg', 'starburst_neg_effects2.jpg'])
def test_the_lost_notice_is_confirmed_on_its_own_frames(behind):
    # the bot's lossless crops of that notice's first second, each put back where it was on the
    # screen: on a plain one, and on farming frames full of effects (what else could match best)
    folder = FIX / 'starburst_dim_sequence'
    index = json.loads((folder / 'index.json').read_text())
    now = _Now()
    detector = sb.StarburstDetector(clock=now)
    results = []
    plain = np.full((768, 1366, 3), 40, np.uint8)
    background = plain if behind is None else cv2.resize(cv2.imread(str(FIX / behind)), (1366, 768))
    for row in index:
        screen = background.copy()
        piece = cv2.imread(str(folder / row['file']))
        x, y = row['at']
        screen[y:y + piece.shape[0], x:x + piece.shape[1]] = piece
        now.t = row['t']
        results.append(detector.update(screen))
        # live it was under the bar on every frame (the edge picture alone), and only the dim rule's
        # second of drifting could confirm it; matched on strokes it is over the bar
        assert sb.DIM_MIN <= _edge_picture_score(screen) < sb.MIN_SCORE
        assert detector.best.score >= sb.MIN_SCORE
    assert results[0] is False and all(results[1:])                 # the plain rule: its second frame
    assert index[-1]['t'] - index[0]['t'] < 1.2
