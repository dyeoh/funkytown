"""Both figure trackers on drawn rounds and on recorded frames, and the filter taking over."""

from __future__ import annotations

import sys
from pathlib import Path

import cv2
import numpy as np
import pytest
from maple_solver.figure import choice, paths
from maple_solver.figure.motion import MotionTracker
from maple_solver.figure.paths import GRAYS_KEPT, GreyFields, PathTracker
from maple_solver.figure.pose_filter import PoseFilter
from maple_solver.figure.template import aim_point
from maple_solver.figure.tracker import PROPOSE_SETTLE, FigureTracker
from structlog.testing import capture_logs

ROOT = Path(__file__).resolve().parents[3]
BENCH_CLIP = ROOT / "assets" / "detection" / "figure" / "bench_clip.npz"
W, H = 758, 508
FPS = 30
WAIT_S, FADE_S = 0.5, 0.6
TRIANGLE = np.array([(0, -52), (50, 40), (-50, 40)], float)
TEE = np.array([(-40, -40), (40, -40), (40, -35), (3, -35), (3, 42), (-3, 42), (-3, -35), (-40, -35)], float)
AROUND = np.linspace(0, 2 * np.pi, 48, endpoint=False)
DISC = np.stack([42 * np.cos(AROUND), 42 * np.sin(AROUND)], 1)
DECOYS = [(130, 120, 10), (300, 400, 70), (560, 110, 40), (640, 380, 100), (420, 250, 25)]
NEVER = (99.0, 99.0)
# The bundled clip's points were recorded on Windows, where the bot runs: there they must not move.
# Another platform's OpenCV rounds the flow differently (2 px apart on the Linux CI runner, 2026-12-23).
CLIP_APART_PX = 0.01 if sys.platform == "win32" else 4.0


@pytest.fixture(autouse=True)
def one_opencv_thread():
    threads = cv2.getNumThreads()
    cv2.setNumThreads(1)
    yield
    cv2.setNumThreads(threads)


def _turned(shape, angle):
    c, s = np.cos(np.radians(angle)), np.sin(np.radians(angle))
    return np.stack([c * shape[:, 0] + s * shape[:, 1], -s * shape[:, 0] + c * shape[:, 1]], 1)


def _relief(image, points):
    for shift, colour in ((0, (70, 110, 140)), (1, (190, 225, 240))):
        cv2.polylines(image, [np.int32(np.round((points + shift * 2) * 8))], True, colour, 2, cv2.LINE_AA, 3)


def _across(t):
    """Right across the decoy in the middle of the field, turning."""
    return 250 + 130 * t, 205 + 25 * t, 60 * t


class Drawn:
    """A round: stone and decoys pan together, one shape waits white, then moves and fades."""

    def __init__(self, path=_across, shape=TRIANGLE, hidden=NEVER, start=NEVER, crosshair=False):
        self.path, self.shape, self.hidden, self.start, self.crosshair = path, shape, hidden, start, crosshair
        noise = np.random.default_rng(4).integers(0, 255, (H + 400, W + 400), np.uint8)
        stone = cv2.normalize(cv2.GaussianBlur(noise, (0, 0), 7), None, 80, 200, cv2.NORM_MINMAX)
        self.stone = cv2.merge([np.uint8(stone * k) for k in (0.55, 0.8, 1.0)])
        for x, y, angle in DECOYS:
            _relief(self.stone, _turned(shape, angle) + np.array([x + 200, y + 200]))

    def pose(self, t):
        return self.path(max(0.0, t - WAIT_S))

    def frame(self, t, cursor=None):
        shift = (200 + 38.0 * t, 200 + 22.0 * t)
        image = cv2.warpAffine(self.stone, np.float32([[1, 0, -shift[0]], [0, 1, -shift[1]]]), (W, H))
        if self.start[0] <= t <= self.start[1]:
            for colour, width in (((255, 190, 110), 26), ((255, 255, 255), 9)):
                cv2.putText(image, "START", (255, 165), cv2.FONT_HERSHEY_SIMPLEX, 2.6, colour, width, cv2.LINE_AA)
        if not self.hidden[0] <= t <= self.hidden[1]:
            x, y, angle = self.pose(t)
            points = _turned(self.shape, angle) + np.array([x, y])
            white = float(np.clip(1 - (t - WAIT_S) / FADE_S, 0, 1))
            fill = image.copy()
            cv2.fillPoly(fill, [np.int32(np.round(points))], (255, 255, 255))
            image = cv2.addWeighted(fill, white, image, 1 - white, 0)
            _relief(image, points)
        if self.crosshair and cursor is not None:
            cv2.circle(image, (round(cursor[0]), round(cursor[1])), 8, (0, 255, 0), 2)
        return image

    def lock(self):
        x, y, angle = self.pose(0.0)
        mask = np.zeros((H, W), np.uint8)
        cv2.fillPoly(mask, [np.int32(np.round(_turned(self.shape, angle) + np.array([x, y])))], 1)
        ys, xs = np.nonzero(mask)
        return (float(xs.mean()), float(ys.mean())), mask > 0, 0.0

    def play(self, tracker, until, every=1):
        """How far (px) the tracker's point is from the shape's centre after every update."""
        far, recent, cursor = [], [], None
        for number in range(int(until * FPS)):
            t = number / FPS
            recent = [*recent, (self.frame(t, cursor), t)][-9:]
            if number % every:
                continue
            cursor = tracker.update(recent[-1][0], t, recent[:-1])
            x, y, _ = self.pose(t)
            far.append(np.hypot(cursor[0] - x, cursor[1] - y))
        return np.array(far)


@pytest.mark.parametrize("make", [PathTracker, FigureTracker])
def test_it_waits_on_the_still_shape_and_follows_it_across_a_decoy(make):
    drawn = Drawn(crosshair=True)
    tracker = make(*drawn.lock())
    assert not tracker.launched
    far = drawn.play(tracker, 3.0)
    assert far[: int(WAIT_S * FPS)].max() < 12
    assert tracker.launched
    assert np.percentile(far[-45:], 80) < 25
    row = tracker.snapshot()
    assert {"est", "fields", "mode", "pair", "vel", "spin"} <= set(row)
    assert set(tracker.describe()) == {"period", "thin", "round", "size"}
    assert set(tracker.aim_state()) == {"xy", "angle", "vel", "spin", "aim_off"}


@pytest.mark.parametrize("make", [PathTracker, FigureTracker])
def test_slow_updates_measure_motion_over_a_short_gap(make):
    drawn = Drawn()
    tracker = make(*drawn.lock())
    far = drawn.play(tracker, 3.0, every=4)
    pair_dt = tracker.pair_dt if isinstance(tracker, PathTracker) else tracker.pf.pair_dt
    assert pair_dt is not None
    assert pair_dt < 0.08  # the updates are 0.13 s apart
    assert np.percentile(far[-10:], 70) < 40


def test_a_round_shape_has_no_angle_and_no_second_opinion():
    drawn = Drawn(shape=DISC)
    tracker = FigureTracker(*drawn.lock())
    assert tracker.round
    assert tracker.motion is None
    assert np.percentile(drawn.play(tracker, 2.2)[-20:], 80) < 25
    assert "motion" not in tracker.snapshot()
    path_tracker = PathTracker(*drawn.lock())
    assert np.percentile(drawn.play(path_tracker, 2.0)[-20:], 80) < 25
    assert path_tracker.round
    assert not path_tracker.poses[:, 2].any()


def test_a_shape_of_strokes_that_starts_under_the_text_is_followed():
    drawn = Drawn(path=lambda t: (300 + 70 * t, 150 + 12 * t, 20 * t), shape=TEE, start=(0.0, 1.3))
    tracker = FigureTracker(*drawn.lock())
    far = drawn.play(tracker, 2.2)
    assert tracker.describe()["thin"]
    assert tracker.launched
    assert np.percentile(far[-15:], 80) < 25


def test_a_shape_that_was_hidden_is_searched_for_in_the_whole_field_and_found():
    drawn = Drawn(hidden=(1.6, 2.1))
    tracker = PathTracker(*drawn.lock())
    far = drawn.play(tracker, 3.4)
    assert tracker.counters()["scans"] > 0
    assert np.percentile(far[-15:], 80) < 25
    older = FigureTracker(*drawn.lock())
    far = drawn.play(older, 3.0)
    assert older.counters()["restarts"] > 0  # the motion tracker lost it and was brought back
    assert np.percentile(far[-10:], 80) < 60


@pytest.mark.parametrize("make", [PathTracker, FigureTracker])
def test_a_target_that_never_moves_counts_as_launched_after_a_while(make):
    drawn = Drawn(path=lambda _t: (250.0, 330.0, 0.0))
    tracker = make(*drawn.lock())
    still = drawn.frame(0.0)
    for number in range(16):
        frame = np.roll(still, number, 1) if number % 2 else still  # the field changes, the time passes
        frame[drawn.lock()[1]] = 255
        tracker.update(frame, number * 0.5)
    assert tracker.launched


def test_a_repeat_changes_nothing_in_the_filter_either():
    drawn = Drawn()
    tracker = FigureTracker(*drawn.lock())
    drawn.play(tracker, 1.2)
    last = drawn.frame(35 / FPS)
    before = tracker.fields, tracker.aim_state(), tracker.pf.pose
    tracker.update(last, 1.3, [(last, 1.25)])
    assert (tracker.fields, tracker.aim_state(), tracker.pf.pose) == before
    tracker.update(drawn.frame(1.35), 1.35)
    assert tracker.fields == before[0] + 1


def test_a_repeat_and_a_field_that_comes_too_soon_change_nothing():
    drawn = Drawn()
    tracker = PathTracker(*drawn.lock())
    drawn.play(tracker, 1.5)
    before = tracker.fields, tracker.aim_state()
    solved = drawn.frame(tracker.t)
    tracker.update(solved, tracker.t + 0.1, [(solved, tracker.t + 0.05)])
    tracker.update(drawn.frame(1.5), tracker.t + 0.01)
    tracker.update(drawn.frame(1.5), tracker.t - 1.0)
    assert (tracker.fields, tracker.aim_state()) == before
    every = PathTracker(*drawn.lock(), min_update_s=0.0)
    drawn.play(every, 1.5)
    assert every.fields > tracker.fields


def test_the_updates_are_timed_with_the_stopwatch_that_was_given():
    ticks = iter(range(10**6))
    drawn = Drawn()

    def stopwatch():
        now = next(ticks)
        return now / 1000, now / 2000

    timed = [PathTracker(*drawn.lock(), stopwatch=stopwatch), FigureTracker(*drawn.lock(), stopwatch=stopwatch)]
    for tracker in timed:
        tracker.update(drawn.frame(0.0), 0.0)
    assert set(timed[0].timings) == {"paths"}
    assert set(timed[1].timings) == {"motion", "background", "filter"}
    # one tick is 1 ms (0.5 ms of CPU). The path tracker reads it before and after, and its filter twice
    # between, round its background; the filter tracker's own filter has its background timed apart
    assert timed[0].timings["paths"] == pytest.approx((3.0, 1.5))
    assert timed[1].timings["motion"] == pytest.approx((1.0, 0.5))
    assert timed[1].timings["background"] == pytest.approx((1.0, 0.5))
    assert timed[1].timings["filter"] == pytest.approx((2.0, 1.0))


def test_a_filter_the_caller_makes_is_used_as_it_is():
    made = []

    def make_filter(*lock):
        made.append(PoseFilter(*lock, seed=8))
        return made[-1]

    lock = Drawn().lock()
    assert FigureTracker(*lock, make_filter=make_filter).pf is made[0]
    assert PathTracker(*lock, make_filter=make_filter).start is made[1]


def test_the_filter_gives_the_points_recorded_for_the_bundled_frames():
    clip = np.load(BENCH_CLIP)
    lock = tuple(float(v) for v in clip["lock"])
    tracker = FigureTracker(lock, clip["mask"].astype(bool), float(clip["t0"]))
    got = np.array([tracker.update(play, float(t)) for play, t in zip(clip["frames"], clip["times"], strict=True)])
    assert np.abs(got - clip["expected"]).max() <= CLIP_APART_PX


# --- inside the trackers ---------------------------------------------------------------------------


def test_paths_turn_back_at_the_walls_as_often_as_it_takes():
    tracker = PathTracker(*Drawn().lock())
    tracker.poses = np.array([[300.0, 100.0, 0.0], [100.0, 100.0, 0.0], [100.0, 100.0, 0.0]])
    tracker.velocities = np.array([[20.0, 0.0, 0.0], [-20.0, 0.0, 0.0], [3.0, 0.0, 0.0]])
    assert tracker._expected(30)[:, 0] == pytest.approx([186.0, 214.0, 190.0])  # two walls, two walls, none
    assert tracker.velocities[:, 0] == pytest.approx([20.0, -20.0, 3.0])


def test_many_turns_on_one_spot_do_not_crowd_out_the_other_paths():
    spot = [[50.0, 50.0, turn] for turn in range(0, 360, 12)]
    poses = np.array(spot + [[90.0 + 12 * k, 90.0, 0.0] for k in range(34)])
    cost = np.zeros((paths.PATHS, len(poses)))
    cost[:, 30:] = 10.0  # the spot is better than anything else
    _came, went = PathTracker._spread(cost, np.zeros((*cost.shape, 3)), poses, paths.BEHIND)
    assert (went < 30).sum() == paths.PER_SPOT
    assert len(went) == paths.PER_SPOT + 34


def _at_angle(true_angle, ahead):
    """A tracker whose cheapest path is at angle 0 while the evidence is ``ahead`` higher near ``true_angle``."""
    tracker = PathTracker(*Drawn().lock())
    tracker.round, tracker.period = False, 360.0
    tracker.poses = np.array([(150.0, 120.0, 0.0), (151.0, 120.0, 2.0)])
    tracker.velocities = np.array([(3.0, -1.0, 4.0), (3.0, -1.0, 4.0)])

    def evidence(poses):
        off = np.abs((poses[:, 2] - true_angle + 180.0) % 360.0 - 180.0)
        return np.where(off < 12.0, 2.5 + ahead, 2.5)

    tracker.evidence = evidence
    return tracker


def test_a_path_is_turned_to_an_angle_that_shows_clearly_more_twice_in_a_row():
    tracker = _at_angle(100.0, ahead=0.5)
    tracker._check_angle()
    assert tracker.poses[0, 2] == 0.0
    tracker._check_angle()
    assert abs(tracker.poses[0, 2] - 100.0) < 12.0
    assert tracker.counters()["flips"] == 1
    assert tuple(tracker.velocities[0]) == (3.0, -1.0, 4.0)


def test_an_angle_that_is_not_clearly_better_is_left():
    tracker = _at_angle(100.0, ahead=paths.FLIP_GAIN - 0.05)
    for _ in range(3):
        tracker._check_angle()
    assert tracker.flips == 0
    tracker = _at_angle(100.0, ahead=0.5)
    tracker.period = 2 * paths.FLIP_APART - 5  # so symmetric that no other angle is left to try
    tracker._check_angle()
    assert tracker._flip_run == 0


def test_only_the_last_greys_are_kept():
    greys = GreyFields()
    play = np.zeros((H, W, 3), np.uint8)
    for number in range(GRAYS_KEPT + 5):
        greys.of(play, float(number))
    assert sorted(greys.by_time) == [float(k) for k in range(5, GRAYS_KEPT + 5)]
    assert greys.pair(np.zeros((254, 379), np.uint8), 20.0, [(play, 19.95)]) is None  # a repeat


def test_a_motion_tracker_that_jumped_restarts_once_and_proposes_again_only_after_settling():
    tracker = FigureTracker(*Drawn().lock())
    tracker.pf.p = np.zeros((4, 6), np.float32)  # launched, as far as the gate cares
    motion, restarts = tracker.motion, []
    assert motion is not None
    motion.restart = lambda _xy, _velocity, t: restarts.append(t)
    motion.dt_used = 0.05

    def step(dx):
        motion.x[0] += dx
        motion.n_new += 1
        tracker._check_speed(float(motion.n_new))

    step(2.0)
    assert not restarts
    step(20.0)  # 400 half px / s: faster than any shape
    step(20.0)  # still fast: not restarted again
    assert tracker.quiet == PROPOSE_SETTLE
    assert len(restarts) == 1
    assert tracker.counters()["jumps"] == 2
    for _ in range(PROPOSE_SETTLE):
        step(2.0)
    assert tracker.quiet == 0


def test_a_motion_tracker_that_is_elsewhere_proposes_only_when_it_has_settled():
    drawn = Drawn()
    tracker = FigureTracker(*drawn.lock())
    drawn.play(tracker, 1.0)
    assert tracker.motion is not None
    for quiet in (3, 0):
        tracker.motion.x[:2] = (300.0, 200.0)  # far from the figure, and slow
        tracker.motion_prev, tracker.quiet = None, quiet
        before, t = tracker.proposals, 1.1 - quiet / 100
        tracker.update(drawn.frame(t), t)
        assert tracker.proposals - before == (0 if quiet else 1)


def test_a_long_step_is_predicted_as_several_ordinary_ones():
    pose_filter, steps = PoseFilter(*Drawn().lock()), []
    pose_filter._predict_field = steps.append
    pose_filter._predict(0.2)
    pose_filter._predict(0.031)
    assert steps == pytest.approx([0.05] * 4 + [0.031])


def test_the_seed_makes_a_run_repeatable_and_another_seed_another_run():
    drawn, points = Drawn(), []
    for seed in (7, 7, 8):
        pose_filter = PoseFilter(*drawn.lock(), seed=seed)
        points.append([pose_filter.update(drawn.frame(k / FPS), k / FPS) for k in range(24)])
    assert points[0] == points[1]
    assert points[0] != points[2]


def test_the_motion_tracker_alone_follows_and_can_be_restarted():
    drawn = Drawn()
    tracker = MotionTracker(*drawn.lock())
    for number in range(36):
        tracker.update(drawn.frame(number / FPS), number / FPS)
    assert tracker.released
    x, y, _ = drawn.pose(35 / FPS)
    assert np.hypot(2 * tracker.x[0] - x, 2 * tracker.x[1] - y) < 40
    tracker.restart((100.0, 90.0), (3.0, 4.0), 2.0)
    assert tracker.x.tolist() == [100.0, 90.0, 3.0, 4.0]


# --- the choice ------------------------------------------------------------------------------------


def test_the_path_tracker_plays_unless_the_setting_says_otherwise():
    assert choice.kind_for() == choice.kind_for(paths_tracker=True) == "paths"
    assert choice.kind_for(paths_tracker=False) == "filter"
    lock = Drawn().lock()
    assert isinstance(choice.make_tracker(*lock), choice.SafeTracker)
    assert isinstance(choice.make_tracker(*lock, "filter"), FigureTracker)


def _broken_from(field):
    """A path tracker that raises at its ``field``-th field after the launch (0: as soon as it is made)."""

    class Broken(PathTracker):
        calls = 0

        def __init__(self, *args):
            if field == 0:
                raise ValueError("broken")
            super().__init__(*args)

        def _follow(self, *args):
            self.calls += 1
            if self.calls >= field:
                raise ValueError("broken")
            super()._follow(*args)

    return Broken


def test_the_filter_goes_on_from_the_last_point():
    drawn, said = Drawn(), []
    tracker = choice.SafeTracker(*drawn.lock(), first=_broken_from(15), on_failure=said.append)
    far = drawn.play(tracker, 2.2)
    assert said == ["ValueError: broken"]
    assert tracker.kind == "filter"
    assert tracker.counters()["fallback"] == "ValueError: broken"
    assert tracker.fields > 16  # both trackers' together
    assert far[-25:].max() < 60  # it did not start over at the lock


def test_a_path_tracker_that_cannot_be_made_or_fails_while_the_target_waits_starts_the_filter_at_the_lock():
    drawn = Drawn()

    class NeverWaits(PathTracker):
        def _wait(self, *_args):
            raise ZeroDivisionError("nothing")

    for first in (_broken_from(0), NeverWaits):
        tracker = choice.SafeTracker(*drawn.lock(), first=first, on_failure=lambda _reason: None)
        assert drawn.play(tracker, WAIT_S).max() < 12
        assert tracker.kind == "filter"
        assert tracker.error is not None


def test_a_failure_nobody_is_told_of_is_logged_with_its_traceback():
    with capture_logs() as records:
        choice.SafeTracker(*Drawn().lock(), first=_broken_from(0))
    assert [(row["event"], row["log_level"], row["launched"]) for row in records] == [
        ("solver.figure_paths_failed", "error", False)
    ]
    assert isinstance(records[0]["exc_info"], ValueError)
    with capture_logs() as records:
        choice.SafeTracker(*Drawn().lock(), first=_broken_from(0), on_failure=lambda _reason: None)
    assert records == []


@pytest.mark.parametrize("breaks_at", [5, 33])
def test_something_that_only_acts_like_a_path_tracker_is_followed_up_as_one(breaks_at):
    class StandIn:
        def __init__(self, *lock):
            self.inner, self.updates = PathTracker(*lock), 0

        def __getattr__(self, name):
            return getattr(self.__dict__["inner"], name)

        def update(self, *frame):
            self.updates += 1
            if self.updates == breaks_at:
                raise ValueError("broken")
            return self.inner.update(*frame)

    drawn = Drawn()
    tracker = choice.SafeTracker(*drawn.lock(), first=StandIn, on_failure=lambda _reason: None)
    far = drawn.play(tracker, breaks_at / FPS + 0.5)
    assert tracker.kind == "filter"
    assert tracker.error == "ValueError: broken"
    assert far[-10:].max() < 40  # from where it was, before the launch and after it


@pytest.mark.parametrize("angle", [0.0, 37.0, 270.0])
def test_the_filter_takes_over_the_place_the_turn_and_the_speed(angle):
    centre, offset = (300.0, 200.0), (14.0, -9.0)
    state = {
        "xy": aim_point(*centre, angle, offset),
        "angle": angle,
        "vel": (80.0, -40.0),
        "spin": 30.0,
        "aim_off": offset,
    }
    tracker = FigureTracker.taking_over(Drawn().lock()[1], state, 5.0, age=0.1)
    assert (tracker.pf.pose[0] * 2, tracker.pf.pose[1] * 2) == pytest.approx((308.0, 196.0))
    assert tracker.pf.pose[2] == pytest.approx(angle + 3.0)
    assert tracker.pf.vel == pytest.approx((40.0, -20.0))
