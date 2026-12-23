"""The figure Lie Detector's lock-on: the still white shape in a countdown, and the standby window."""

from __future__ import annotations

import json
from pathlib import Path

import cv2
import numpy as np
import pytest
from maple_solver.figure import lock as fl

ROOT = Path(__file__).resolve().parents[3]
FIXTURES = ROOT / "tests" / "fixtures" / "lie_detector"
PLAY_H, PLAY_W = 508, 758
FPS = 20
WHITE = (255, 255, 255)
GLOW = (255, 200, 120)


def _picture(name):
    image = cv2.imread(str(FIXTURES / name))
    assert image is not None
    return image


def _run(frames):
    """(finder, lock, when) of a countdown [(play area, t), ...], stopped at the lock."""
    finder = fl.LockFinder()
    for play, t in frames:
        lock = finder.update(play, t)
        if lock is not None:
            return finder, lock, t
    return finder, None, None


def _drawn(draw, seconds=2.0):
    for number in range(int(seconds * FPS) + 1):
        frame = np.full((PLAY_H, PLAY_W, 3), 120, np.uint8)
        draw(frame, number)
        yield frame, number / FPS


def test_one_real_countdown_frame_shows_the_white_shape_and_a_running_round_none():
    lock = fl.find_lock(_picture("figure_countdown_play.jpg"))
    assert lock == pytest.approx((515, 196), abs=4)
    assert fl.find_lock(_picture("figure_round_play.jpg")) is None


def test_the_still_shape_is_locked_and_not_the_countdown_digit():
    folder = FIXTURES / "figure_countdown_maple_2012"
    x0, y0, x1, y1 = fl.PLAY_RECT
    rows = json.loads((folder / "frames.json").read_text(encoding="utf-8"))["frames"]
    finder, lock, _ = _run((_picture(f"{folder.name}/{row['file']}")[y0:y1, x0:x1], row["t"]) for row in rows)
    assert lock == pytest.approx((318, 327), abs=6)
    assert not finder.bridged
    assert finder.mask is not None
    assert 10500 <= int(finder.mask.sum()) <= 12500


def test_a_shape_under_the_countdown_is_locked_by_the_second_way():
    folder = FIXTURES / "figure_countdown_under_digits_2112"
    meta = json.loads((folder / "frames.json").read_text(encoding="utf-8"))
    x, y = meta["at"]

    def frames():
        for row in meta["frames"]:
            crop = _picture(f"{folder.name}/{row['file']}")
            play = np.full((PLAY_H, PLAY_W, 3), 120, np.uint8)
            play[y : y + crop.shape[0], x : x + crop.shape[1]] = crop
            yield play, row["t"]

    finder, lock, at = _run(frames())
    assert lock == pytest.approx((334, 177), abs=4)
    assert finder.bridged
    assert finder.mask is not None
    assert 880 <= int(finder.mask.sum()) <= 1000  # the whole X, not the part a digit left of it
    assert at >= fl.LOCK_STILL_S + fl.BRIDGE_WAIT_S  # the first way had its turn


def test_a_digit_in_its_glow_is_never_the_lock():
    def digit(frame, _number):
        cv2.rectangle(frame, (350, 90), (410, 160), GLOW, -1)
        cv2.rectangle(frame, (368, 100), (392, 150), WHITE, -1)

    assert _run(_drawn(digit, 3.0))[1] is None


def test_a_shape_that_moves_or_goes_away_is_not_still():
    def moving(frame, number):
        cv2.rectangle(frame, (100 + 9 * number, 300), (140 + 9 * number, 340), WHITE, -1)

    def flickering(frame, number):
        if number % 20 < 10:
            cv2.rectangle(frame, (100, 300), (140, 340), WHITE, -1)

    assert _run(_drawn(moving))[1] is None
    assert _run(_drawn(flickering))[1] is None


def test_what_the_crosshair_hides_and_a_loose_piece_belong_to_the_shape():
    def crosshair(frame, _number):
        cv2.circle(frame, (300, 320), 40, WHITE, -1)
        cv2.circle(frame, (310, 320), 11, (0, 0, 0), -1)
        cv2.circle(frame, (310, 320), 8, (0, 255, 0), -1)

    def pieces(frame, _number):
        cv2.rectangle(frame, (280, 300), (360, 308), WHITE, -1)
        cv2.rectangle(frame, (316, 312), (324, 380), WHITE, -1)
        cv2.circle(frame, (600, 420), 8, (0, 255, 0), -1)  # the crosshair, elsewhere

    finder, lock, _ = _run(_drawn(crosshair))
    assert lock == pytest.approx((300, 320), abs=2)
    assert finder.mask is not None
    assert finder.mask[320, 310]
    finder, _, _ = _run(_drawn(pieces))
    assert finder.mask is not None
    assert finder.mask[304, 290]
    assert finder.mask[360, 320]


def test_the_most_complete_recent_mask_is_taken_when_the_glow_hides_part():
    def clipped(frame, number):
        cv2.rectangle(frame, (300, 200), (310, 300), WHITE, -1)
        if number >= 12:
            cv2.rectangle(frame, (290, 190), (320, 214), GLOW, -1)

    finder, _, _ = _run(_drawn(clipped))
    assert finder.mask is not None
    assert int(finder.mask.sum()) == 11 * 101


def test_a_larger_mask_counts_only_when_it_contains_the_current_one_and_is_not_much_larger():
    now = np.arange(100, 200)
    whole, elsewhere, letter = np.arange(95, 205), np.arange(300, 410), np.arange(0, 400)
    assert fl.most_complete(now, [elsewhere, letter]) is now
    assert fl.most_complete(now, [elsewhere, whole, letter]) is whole


def test_the_standby_window_is_told_from_the_game_by_its_sprite():
    sprite = cv2.imread(str(ROOT / "assets" / "game" / "ui.figure.standby.png"), cv2.IMREAD_UNCHANGED)
    window = _picture("figure_standby_window.png")
    assert fl.is_standby(window, (20, 20, 448, 396), sprite)
    assert not fl.is_standby(_picture("figure_countdown_play.jpg"), (0, 0, 758, 508), sprite)
    assert not fl.is_standby(window, (window.shape[1] - 30, 20, 448, 396), sprite)  # cut off by the edge
    assert not fl.is_standby(window, None, sprite)
    assert not fl.is_standby(window, (20, 20, 448, 396), None)
