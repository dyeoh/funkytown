"""The entry notice's decisions: a track that drifts like the notice, the detector's rules, the tracker's rules.

Most cases drive them with a scripted look (the scores, places and text lines given frame by
frame); the last ones run the real matcher on the recorded pictures and the 2026-12-13 round.
"""

from __future__ import annotations

import json
from pathlib import Path

import cv2
import numpy as np
import pytest
from maple_core.timing import FakeClock
from maple_solver.entry_notice.detector import (
    CONFIDENT,
    CONFIRM_CHECKS,
    DIM_LINES,
    DIM_MIN,
    DIM_S,
    GONE_CHECKS,
    PIN_CHECKS,
    NoticeDetector,
)
from maple_solver.entry_notice.matching import (
    CONFIRM_LINES,
    MIN_SCORE,
    TILTS,
    NoticeMatcher,
    Point,
    Sighting,
    match_at_tilt,
)
from maple_solver.entry_notice.track import (
    TRACK_EXTENT_PX,
    TRACK_FRAMES,
    TRACK_GAP_S,
    TRACK_S,
    TRACK_STEP_PX,
    better,
    distance,
    drifts_like_the_notice,
    extended,
)
from maple_solver.entry_notice.tracker import (
    HOLD_MIN,
    HOLD_PX,
    HOLD_REACH_PX,
    LINE_MIN,
    SWEEP_PER_FRAME,
    TRACK_MIN,
    NoticeTracker,
)
from maple_vision.assets.registry import AssetRegistry, Decode

ROOT = Path(__file__).resolve().parents[3]
FIX = ROOT / "tests" / "fixtures" / "lie_detector"
BLOCK = (168, 144)
EVERY_S = 0.06
ROUND = len(TILTS) + PIN_CHECKS + 1  # updates that show a still frame at every tilt and confirm it
SWEEP_FRAMES = -(-len(TILTS) // SWEEP_PER_FRAME)
NOTHING = (84, 72, 0.2)
SEEN = Sighting(score=0.8, box=(316, 228, 168, 144), centre=(400, 300))


def at(x: int, y: int, score: float = 0.8, angle: float = 0.0) -> Sighting:
    w, h = BLOCK
    return Sighting(score=score, box=(x - w // 2, y - h // 2, w, h), centre=(x, y), angle=angle)


class Look:
    """A scripted look: frame by frame, the upright match, a turned match per tilt, the share of the text lines."""

    def __init__(self, upright, tilted=None, lines: float = 1.0) -> None:
        self.upright = list(upright)  # (x, y, score) per frame, or None
        self.tilted = tilted or {}  # tilt -> scores, one per call, the last repeating
        self.lines = lines
        self.frame = 0
        self.tried: list[float] = []

    def score_frame(self, frame) -> tuple[float, Point | None]:
        place = self.upright[min(self.frame, len(self.upright) - 1)]
        if place is None:
            return 0.0, None
        x, y, score = place
        return score, (x - BLOCK[0] // 2, y - BLOCK[1] // 2)

    def sighting(self, score: float, top_left: Point, tilt: float = 0.0, back=None) -> Sighting:
        return at(top_left[0] + BLOCK[0] // 2, top_left[1] + BLOCK[1] // 2, score, tilt)

    def best_match(self, frame, tilt: float = 0.0) -> Sighting | None:
        self.tried.append(tilt)
        if not tilt:
            return match_at_tilt(self, frame, 0.0)
        scores = self.tilted.get(tilt, [0.2])
        score = scores.pop(0) if len(scores) > 1 else scores[0]
        return at(400, 300, score, float(tilt))

    def lines_present(self, frame, found) -> float:
        return self.lines


def updates(detector: NoticeDetector, look: Look, clock: FakeClock, frames: int) -> list[bool]:
    answers = []
    for _ in range(frames):
        answers.append(detector.update(None))
        look.frame += 1
        clock.advance(EVERY_S)
    return answers


def run(upright, tilted=None, lines: float = 1.0, frames: int | None = None) -> tuple[list[bool], NoticeDetector]:
    look, clock = Look(upright, tilted, lines), FakeClock()
    detector = NoticeDetector(look, clock)
    return updates(detector, look, clock, frames or len(look.upright)), detector


def wandering(x: int, y: int, score: float, frames: int = 30) -> list[tuple[int, int, float]]:
    return [(x + 2 * k, y + 2 * k, score) for k in range(frames)]


# --- a track ---------------------------------------------------------------------------------------


def test_a_track_goes_on_near_its_last_place_and_drops_what_is_old():
    track = extended([], at(100, 100, 0.5), 0.0, 0.4, TRACK_S)
    track = extended(track, at(100 + TRACK_STEP_PX, 100, 0.5), 0.1, 0.4, TRACK_S)
    assert len(track) == 2
    assert extended(track, at(200, 100, 0.5), 0.2, 0.4, TRACK_S) == track  # too far: left out
    assert extended(track, at(130, 100, 0.3), 0.2, 0.4, TRACK_S) == track  # too weak: left out
    later = extended(track, at(130, 100, 0.5), 0.1 + TRACK_GAP_S + 0.01, 0.4, TRACK_S)
    assert [sighting.centre for _t, sighting in later] == [(130, 100)]  # a hole: it starts anew
    long: list[tuple[float, Sighting]] = []
    for k in range(11):  # a sighting every 0.1 s for a second
        long = extended(long, at(100 + k, 100, 0.5), k / 10, 0.4, TRACK_S)
    assert [round(t, 1) for t, _s in long] == [0.3, 0.4, 0.5, 0.6, 0.7, 0.8, 0.9, 1.0]  # the last 0.75 s
    assert extended([(0.0, at(100, 100))], None, 0.2, 0.4, 0.1) == []  # too old for the window, even unextended


def test_a_track_given_is_not_changed():
    track = [(0.0, at(100, 100, 0.5))]
    extended(track, at(101, 100, 0.5), 0.05, 0.4, TRACK_S)
    assert len(track) == 1


def drift(steps: list[tuple[int, int]], every_s: float = 0.1) -> list[tuple[float, Sighting]]:
    return [(k * every_s, at(x, y, 0.5)) for k, (x, y) in enumerate(steps)]


def test_what_drifts_like_the_notice():
    assert drifts_like_the_notice(drift([(100 + 3 * k, 100 + 2 * k) for k in range(6)]))
    assert not drifts_like_the_notice(drift([(100, 100)] * 8))  # UI text: still
    assert not drifts_like_the_notice(drift([(100 + 6 * k, 100) for k in range(8)]))  # a banner: along x only
    assert not drifts_like_the_notice(drift([(100 + 3 * k, 100 + 2 * k) for k in range(TRACK_FRAMES - 1)], 0.5))
    assert not drifts_like_the_notice(drift([(100 + 3 * k, 100 + 2 * k) for k in range(5)], 0.1))  # 0.4 s
    far = [(100 + 25 * k, 100 + 20 * k) for k in range(6)]
    assert not drifts_like_the_notice(drift(far))  # 100 px down: further than the notice goes
    assert not drifts_like_the_notice(drift([(100 + k % 2, 100 + k % 2) for k in range(8)]))  # 8 px in all
    wide = [(100 + 20 * k, 100 + 2 * k) for k in range(6)]  # 100 px across in 0.5 s: text on a panning screen
    assert not drifts_like_the_notice(drift(wide))
    assert drifts_like_the_notice(drift([(100 + 3 * k, 100 + 2 * k) for k in range(6)]), rise_min=10)
    assert not drifts_like_the_notice(drift([(100 + 3 * k, 100 + 2 * k) for k in range(6)]), rise_min=11)
    assert TRACK_EXTENT_PX == 80


def test_distance_and_the_better_of_two():
    assert distance((0, 0), (3, 4)) == 5.0
    low, high = at(0, 0, 0.4), at(0, 0, 0.6)
    assert better(low, high) is high
    assert better(high, low) is high
    assert better(None, low) is low
    assert better(low, None) is low
    assert better(None, None) is None
    same = at(0, 0, 0.4)
    assert better(low, same) is low


# --- the detector: upright -------------------------------------------------------------------------


def test_one_confident_check_is_enough_and_two_ordinary_ones_are():
    assert run([(400, 300, CONFIDENT)], frames=1)[0] == [True]
    assert run([(400, 300, MIN_SCORE)], frames=CONFIRM_CHECKS)[0] == [False] * (CONFIRM_CHECKS - 1) + [True]
    answers, detector = run([(400, 300, MIN_SCORE), NOTHING, (400, 300, MIN_SCORE)], frames=3)
    assert answers == [False, False, False]  # the streak is broken
    assert detector.last is not None
    assert detector.last.score == MIN_SCORE


def test_an_upright_match_does_not_confirm_without_every_text_line():
    score = (MIN_SCORE + CONFIDENT) / 2
    assert not any(run([(316, 228, score)], lines=CONFIRM_LINES - 0.01, frames=2 * CONFIRM_CHECKS)[0])
    assert not any(run([(316, 228, CONFIDENT)], lines=CONFIRM_LINES - 0.01, frames=2)[0])
    assert run([(316, 228, score)], lines=CONFIRM_LINES, frames=CONFIRM_CHECKS)[0][-1] is True


def test_the_best_upright_match_and_its_score_are_kept_whatever_they_are():
    _answers, detector = run([(400, 300, 0.31)], frames=1)
    assert detector.best is not None
    assert detector.best.score == 0.31
    assert detector.last_score == 0.31
    _answers, detector = run([None], frames=1)
    assert detector.best is None
    assert detector.last_score == 0.0


# --- the detector: turned --------------------------------------------------------------------------


def test_one_good_tilted_check_is_not_yet_a_notice():
    answers, _detector = run([NOTHING], {TILTS[0]: [0.56, 0.3]}, frames=1 + PIN_CHECKS + 2)
    assert answers == [False] * (PIN_CHECKS + 3)


def test_two_sightings_at_a_pinned_tilt_confirm_only_with_one_sure():
    assert not any(run([NOTHING], {TILTS[0]: [0.51, 0.53, 0.53, 0.53]}, frames=1 + PIN_CHECKS)[0])
    answers, detector = run([NOTHING], {TILTS[0]: [0.51, 0.53, 0.56]}, frames=3)
    assert answers == [False, False, True]
    assert detector.last is not None
    assert detector.last.score == 0.56
    assert detector.last.angle == TILTS[0]


def test_sightings_at_a_pinned_tilt_do_not_confirm_without_every_text_line():
    assert not any(run([NOTHING], {TILTS[0]: [0.51, 0.53, 0.56]}, CONFIRM_LINES - 0.01, frames=1 + PIN_CHECKS + 2)[0])
    assert run([NOTHING], {TILTS[0]: [0.51, 0.53, 0.56]}, CONFIRM_LINES, frames=3)[0] == [False, False, True]


def test_a_confirmed_turned_notice_is_followed_until_it_has_gone():
    look, clock = Look([NOTHING], {TILTS[0]: [0.56, 0.56, 0.56, 0.6, 0.3]}), FakeClock()
    detector = NoticeDetector(look, clock)
    assert updates(detector, look, clock, 4) == [False, False, True, True]
    assert updates(detector, look, clock, GONE_CHECKS) == [False] * GONE_CHECKS
    assert detector._pin is None


def test_a_followed_turned_notice_holds_a_little_under_the_bar():
    assert run([NOTHING], {TILTS[0]: [0.56, 0.56, 0.56, 0.50, 0.48]}, frames=5)[0] == [False, False, True, True, False]


def test_a_tilt_that_is_not_pinned_hands_the_round_on():
    look, clock = Look([NOTHING]), FakeClock()
    detector = NoticeDetector(look, clock)
    updates(detector, look, clock, len(TILTS) + 1)
    assert look.tried == [*TILTS, TILTS[0]]
    assert detector.best_tilted is not None
    assert detector.best_tilted.angle == TILTS[0]


def test_reset_forgets_a_pinned_tilt_the_upright_streak_and_a_dim_track():
    look, clock = Look([(400, 300, MIN_SCORE)], {TILTS[0]: [0.56]}), FakeClock()
    detector = NoticeDetector(look, clock)
    look.upright = [(400, 300, 0.4)]
    detector.update(None)
    assert detector._pin is not None
    detector._streak = 1
    detector.reset()
    assert detector._pin is None
    assert detector._streak == 0
    assert detector._dim == []


# --- the detector: dim -----------------------------------------------------------------------------


def test_a_dim_match_that_behaves_like_the_notice_is_confirmed_after_a_second():
    answers, detector = run(wandering(330, 330, 0.52))
    first = answers.index(True)
    assert DIM_S <= first * EVERY_S < DIM_S + 0.2
    assert all(answers[first:])
    assert detector.last is not None
    assert detector.last.score == 0.52
    assert detector.last.centre[0] > 330


@pytest.mark.parametrize(
    ("upright", "lines"),
    [
        ([(500, 224, 0.52)] * 40, 1.0),  # the game menu: it does not move
        ([(900 - 12 * k, 224 + (k % 2) * 2, 0.52) for k in range(40)], 1.0),  # a banner: along x, 2 px jitter
        (wandering(330, 330, 0.52, frames=40), DIM_LINES - 0.05),  # wanders, a text line missing
        (wandering(330, 330, DIM_MIN - 0.02, frames=40), 1.0),  # too weak
        ([(500, 224, 0.50)] * 50 + [(500, 233, 0.50)] * 3, 1.0),  # still for 3 s, then one 9 px step
        ([(330 + 9 * k, 330 + 7 * k, 0.52) for k in range(40)], 1.0),  # text on a panning screen
        ([(500 + k % 3, 400 - 9 * k, 0.52) for k in range(40)], 1.0),  # damage numbers floating up
    ],
)
def test_what_is_not_the_notice_is_never_confirmed_dimly(upright, lines):
    assert not any(run(upright, lines=lines)[0])


def test_a_dim_notice_that_stops_wandering_is_no_longer_confirmed_and_one_that_goes_ends():
    answers, _detector = run(wandering(330, 330, 0.52, frames=25) + [(378, 378, 0.52)] * 40)
    assert answers[24] is True
    assert not any(answers[-10:])
    gone = wandering(330, 330, 0.52, frames=25) + [NOTHING] * 3 + wandering(330, 330, 0.52, frames=10)
    answers, _detector = run(gone)
    assert answers[24] is True
    assert not any(answers[25:])


def test_an_upright_confirmation_clears_the_dim_track():
    answers, detector = run([*wandering(330, 330, 0.52, frames=10), (360, 360, CONFIDENT)])
    assert answers[-1] is True
    assert detector._dim == []


# --- the tracker -----------------------------------------------------------------------------------


def follow(tracker: NoticeTracker, look: Look, frames: int, *, timed: bool = True) -> list[bool]:
    found = []
    for k in range(frames):
        look.frame = k
        found.append(tracker.find(None, k * EVERY_S if timed else None)[1])
    return found


def drifting(x: int, y: int, score: float, frames: int = 12) -> list[tuple[int, int, float]]:
    return [(x + 3 * k, y + 2 * k, score) for k in range(frames)]


def test_the_tracker_takes_its_own_tilt_at_once_and_another_on_the_second_frame():
    look = Look([(400, 300, 0.8)] + [(400, 300, 0.2)] * 20, {12: [0.6]})
    tracker = NoticeTracker(look)
    assert follow(tracker, look, 1) == [True]
    seen = []
    for k in range(1, SWEEP_FRAMES + 1):
        look.frame = k
        found, is_it = tracker.find(None)
        assert found is not None
        seen.append((found.angle, is_it))
        if found.angle == 12:
            break
    assert seen[-1] == (12, False)
    assert not any(is_it for _angle, is_it in seen)
    assert tracker.find(None)[1] is True
    assert tracker.tilt == 12
    assert tracker.find(None)[1] is True


def test_the_tracker_tries_every_other_tilt_within_a_few_frames():
    look = Look([(400, 300, 0.2)])
    tracker = NoticeTracker(look)
    for _ in range(SWEEP_FRAMES):
        before = len(look.tried)
        tracker.find(None)
        assert len(look.tried) - before == 1 + SWEEP_PER_FRAME
    assert set(look.tried) == {0.0, *TILTS}


def test_a_sighting_at_another_tilt_that_is_not_there_again_is_dropped():
    look = Look([(400, 300, 0.2)], {TILTS[0]: [0.6, 0.3]})
    tracker = NoticeTracker(look)
    assert follow(tracker, look, 2) == [False, False]
    assert tracker.tilt == 0
    assert tracker._other is None


def test_the_tracker_holds_a_turned_notice_a_little_under_the_bar():
    assert NoticeTracker(Look([NOTHING], {12: [0.50]}), tilt=12).find(None)[1] is True
    assert NoticeTracker(Look([NOTHING], {12: [0.48]}), tilt=12).find(None)[1] is False


def test_the_tracker_reports_nothing_found_with_the_best_match():
    found, is_it = NoticeTracker(Look([NOTHING]), tilt=12).find(None)
    assert is_it is False
    assert found is not None
    assert found.score == 0.2


def test_a_notice_just_seen_is_held_under_the_bar_near_its_place():
    def held(place, seen: Sighting | None = SEEN) -> bool:
        return NoticeTracker(Look([place]), seen=seen).find(None, 0.0)[1]

    assert held((410, 305, 0.52))
    assert not held((410, 305, HOLD_MIN - 0.01))
    assert not held((400 + HOLD_PX + 5, 300, 0.52))
    assert not held((410, 305, 0.52), seen=None)


def test_holds_follow_a_drift_and_cannot_wander_off():
    look = Look([(400 + 25 * k, 300, 0.50) for k in range(1, 5)])
    assert follow(NoticeTracker(look, seen=at(400, 300)), look, 4) == [True] * 4
    look = Look([(400 + 35 * k, 300, 0.50) for k in range(1, 8)])
    found = follow(NoticeTracker(look, seen=at(400, 300)), look, 7)
    assert found[:3] == [True] * 3
    assert not any(found[4:])
    reach = max(400 + 35 * (k + 1) for k, ok in enumerate(found) if ok) - 400
    assert reach <= HOLD_REACH_PX


def test_a_sure_sighting_moves_the_anchor():
    steps = [(430, 300, 0.50), (460, 300, 0.50), (490, 300, 0.80), (520, 300, 0.50), (550, 300, 0.50), (580, 300, 0.50)]
    look = Look(steps)
    assert follow(NoticeTracker(look, seen=at(400, 300)), look, 6) == [True] * 6


def clicked_tracker(look: Look) -> NoticeTracker:
    tracker = NoticeTracker(look, seen=at(300, 300))
    tracker.clicked((300, 300))
    tracker.jumped()
    return tracker


def test_a_low_match_is_followed_after_a_click_once_it_has_drifted_for_a_while():
    look = Look(drifting(700, 200, 0.40))
    found = follow(clicked_tracker(look), look, 12)
    first = found.index(True)
    assert first * EVERY_S >= TRACK_S
    assert first + 1 >= TRACK_FRAMES
    assert all(found[first:])


@pytest.mark.parametrize(
    ("upright", "lines"),
    [
        ([(700, 200, 0.43)] * 30, 1.0),  # UI text: the same pixel every frame
        ([(500 + 6 * k, 152, 0.45) for k in range(30)], 1.0),  # scrolling text: along x only
        (drifting(330, 320, 0.45, frames=8), 1.0),  # what stayed at the clicked spot
        (drifting(700, 200, TRACK_MIN - 0.02, frames=30), 1.0),  # too weak
        (drifting(700, 200, 0.40, frames=30), LINE_MIN - 0.05),  # the COMBO counter: a line missing
    ],
)
def test_what_does_not_move_like_the_notice_is_not_followed(upright, lines):
    look = Look(upright, lines=lines)
    assert not any(follow(clicked_tracker(look), look, len(upright)))


def test_without_a_click_or_a_time_a_low_match_is_never_followed():
    look = Look(drifting(700, 200, 0.40))
    assert not any(follow(NoticeTracker(look, seen=at(300, 300)), look, 12))
    assert not any(follow(clicked_tracker(look), look, 12, timed=False))


def test_a_look_at_another_tilt_does_not_break_the_low_track():
    look = Look(drifting(700, 200, 0.40, frames=14), {TILTS[3]: [0.2, 0.6, 0.2]})
    found = follow(clicked_tracker(look), look, 14)
    assert found.index(True) * EVERY_S < TRACK_S + 0.2


# --- the real matcher ------------------------------------------------------------------------------


@pytest.fixture(scope="module")
def matcher() -> NoticeMatcher:
    registry = AssetRegistry.from_dir(ROOT / "assets")
    entry = registry.entry_for_file("detection/lie_detector/starburst_text_edges.png")
    assert entry is not None
    return NoticeMatcher(registry.load(entry.id, decode=Decode.GRAY))


def confirmed_after(
    matcher: NoticeMatcher, frame: np.ndarray, frames: int = ROUND
) -> tuple[int | None, Sighting | None]:
    detector = NoticeDetector(matcher, FakeClock())
    for n in range(1, frames + 1):
        if detector.update(frame):
            return n, detector.last
    return None, None


@pytest.mark.parametrize(
    ("name", "tilt"),
    [
        ("starburst_green.jpg", 0.0),
        ("starburst_tilted_1.png", 12),
        ("starburst_rainbow_1.png", 7),
        ("starburst_turned_faint_1.png", -16),
    ],
)
def test_recorded_notices_are_confirmed_within_one_round(matcher, name, tilt):
    n, found = confirmed_after(matcher, cv2.imread(str(FIX / name)))
    assert n is not None
    assert found is not None
    assert abs(found.angle - tilt) <= 3


@pytest.mark.parametrize(
    "name", ["starburst_neg_boss_banner_1.png", "starburst_neg_effects2.jpg", "starburst_neg_jail.jpg"]
)
def test_banners_and_effects_are_never_confirmed(matcher, name):
    assert confirmed_after(matcher, cv2.imread(str(FIX / name)), frames=3 * ROUND) == (None, None)


def test_the_lost_notice_is_confirmed_on_its_own_frames(matcher):
    folder = FIX / "starburst_dim_sequence"
    clock = FakeClock()
    detector = NoticeDetector(matcher, clock)
    answers = []
    for row in json.loads((folder / "index.json").read_text(encoding="utf-8")):
        screen = np.full((768, 1366, 3), 40, np.uint8)
        piece = cv2.imread(str(folder / row["file"]))
        x, y = row["at"]
        screen[y : y + piece.shape[0], x : x + piece.shape[1]] = piece
        clock.advance(row["t"] - clock.now())
        answers.append(detector.update(screen))
    assert answers[0] is False
    assert all(answers[1:])


def test_the_lost_round_of_2026_12_13_is_held_and_followed():
    rows = [json.loads(line) for line in (FIX / "starburst_lost_20261213_notice.jsonl").read_text().splitlines()]
    look = Look([(r["box"][0] + 84, r["box"][1] + 72, r["score"]) for r in rows], lines=0.4)
    tracker = NoticeTracker(look, seen=at(322, 334, 0.585))
    found = {}
    for k, row in enumerate(rows):
        look.frame = k
        if row["state"] == "click":
            tracker.clicked((row["box"][0] + 84, row["box"][1] + 72))
        found[row["i"]] = tracker.find(None, row["t"])[1]
    assert all(found[i] for i in range(19))
    after_jump = [i for i in range(24, 38) if found[i]]
    assert after_jump
    assert rows[after_jump[0]]["t"] - rows[24]["t"] <= 0.7
    assert all(found[i] for i in range(after_jump[0], 38))
