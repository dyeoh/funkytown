"""The path tracker of the figure Lie Detector on drawn rounds: stone and decoys pan, one shape moves."""

import cv2
import numpy as np
import pytest
from src.detection.figure import choice, paths
from src.detection.figure.paths import PathTracker
from src.detection.figure.template import Template, aim_point, symmetry_period
from src.detection.figure.tracker import FigureTracker
from src.modules import figure_solver as fs

W, H = 758, 508
FPS = 30
TRIANGLE = np.array([(0, -52), (50, 40), (-50, 40)], float)
WAIT_S, FADE_S = 0.5, 0.6
DECOYS = [(130, 120, 10), (300, 400, 70), (560, 110, 40), (640, 380, 100), (420, 250, 25)]


def _turned(shape, angle):
    """As template.py turns: counter-clockwise on screen."""
    c, s = np.cos(np.radians(angle)), np.sin(np.radians(angle))
    return np.stack([c * shape[:, 0] + s * shape[:, 1], -s * shape[:, 0] + c * shape[:, 1]], 1)


def _relief(image, points):
    """The game's double outline."""
    for shift, colour in ((0, (70, 110, 140)), (1, (190, 225, 240))):
        cv2.polylines(image, [np.int32(np.round((points + shift * 2) * 8))], True, colour, 2, cv2.LINE_AA, 3)


class Round:
    """Draws the field at any time; ``path(t)`` gives the figure's (x, y, angle), t from its launch."""

    def __init__(self, path, shape=TRIANGLE, hidden=(9.0, 9.0), pan=(38.0, 22.0)):
        self.path, self.shape, self.hidden, self.pan = path, shape, hidden, pan
        noise = np.random.default_rng(4).integers(0, 255, (H + 400, W + 400), np.uint8)
        stone = cv2.normalize(cv2.GaussianBlur(noise, (0, 0), 7), None, 80, 200, cv2.NORM_MINMAX)
        self.stone = cv2.merge([np.uint8(stone * k) for k in (0.55, 0.8, 1.0)])
        for x, y, angle in DECOYS:
            _relief(self.stone, _turned(shape, angle) + (x + 200, y + 200))

    def frame(self, t):
        shift = (200 + self.pan[0] * t, 200 + self.pan[1] * t)
        image = cv2.warpAffine(self.stone, np.float32([[1, 0, -shift[0]], [0, 1, -shift[1]]]), (W, H))
        x, y, angle = self.path(max(0.0, t - WAIT_S))
        points = _turned(self.shape, angle) + (x, y)
        if not self.hidden[0] <= t <= self.hidden[1]:
            white = np.clip(1 - (t - WAIT_S) / FADE_S, 0, 1)
            fill = image.copy()
            cv2.fillPoly(fill, [np.int32(np.round(points))], (255, 255, 255))
            image = cv2.addWeighted(fill, float(white), image, float(1 - white), 0)
            _relief(image, points)
        return image

    def lock(self):
        x, y, angle = self.path(0.0)
        mask = np.zeros((H, W), np.uint8)
        cv2.fillPoly(mask, [np.int32(np.round(_turned(self.shape, angle) + (x, y)))], 1)
        ys, xs = np.nonzero(mask)
        return (float(xs.mean()), float(ys.mean())), mask > 0

    def play(self, tracker, until, every=1):
        """Distances (px) between the tracker's point and the figure's centre after every update."""
        frames = [(self.frame(k / FPS), k / FPS) for k in range(int(until * FPS))]
        far = []
        for k in range(0, len(frames), every):
            image, t = frames[k]
            got = tracker.update(image, t, frames[max(0, k - 8):k])
            x, y, _ = self.path(max(0.0, t - WAIT_S))
            far.append(np.hypot(got[0] - x, got[1] - y))
        return np.array(far)


def _across(t):
    """Right across the decoy in the middle of the field, turning."""
    return 250 + 130 * t, 205 + 25 * t, 60 * t


def _tracker(drawn):
    return PathTracker(*drawn.lock(), 0.0)


def test_it_waits_on_the_still_figure_and_then_follows_it_across_a_decoy():
    drawn = Round(_across)
    tracker = _tracker(drawn)
    far = drawn.play(tracker, WAIT_S)
    assert not tracker.launched and far.max() < 12
    drawn = Round(_across)
    tracker = _tracker(drawn)
    far = drawn.play(tracker, 3.0)
    assert tracker.launched and np.percentile(far[-45:], 90) < 15


def test_slow_updates_measure_motion_over_a_short_gap_and_keep_up():
    drawn = Round(_across)
    tracker = _tracker(drawn)
    far = drawn.play(tracker, 3.0, every=4)
    assert tracker.pair_dt == pytest.approx(paths.PAIR_S, abs=0.02)
    assert np.percentile(far[-12:], 80) < 25


def test_a_figure_cut_off_by_the_edge_is_not_taken_for_a_whole_decoy():
    def along_the_bottom(t):
        return 180 + 110 * t, min(400 + 110 * t, 492), 0.0
    drawn = Round(along_the_bottom)
    tracker = _tracker(drawn)
    far = drawn.play(tracker, 3.0)
    assert np.percentile(far[-30:], 80) < 25


def test_a_figure_that_was_hidden_is_found_again():
    drawn = Round(_across, hidden=(1.6, 1.9))
    tracker = _tracker(drawn)
    far = drawn.play(tracker, 3.2)
    assert np.percentile(far[-15:], 80) < 25


def test_it_goes_on_after_half_a_second_without_a_picture():
    drawn = Round(_across)
    tracker = _tracker(drawn)
    frames = [(drawn.frame(k / FPS), k / FPS) for k in range(100)]
    for k in [*range(45), *range(60, 100)]:                       # half a second without a picture
        point = tracker.update(*frames[k], frames[max(0, k - 8):k] if k < 45 else frames[max(60, k - 8):k])
    x, y, _ = _across(99 / FPS - WAIT_S)
    assert np.hypot(point[0] - x, point[1] - y) < 25


def test_paths_turn_back_at_the_walls_as_often_as_it_takes():
    tracker = _tracker(Round(_across))
    tracker.poses = np.array([[300.0, 100.0, 0.0], [100.0, 100.0, 0.0], [100.0, 100.0, 0.0]])
    tracker.velocities = np.array([[20.0, 0.0, 0.0], [-20.0, 0.0, 0.0], [3.0, 0.0, 0.0]])
    expected = tracker._expected(30)
    assert expected[:, 0] == pytest.approx([186.0, 214.0, 190.0])      # two walls, two walls, none
    assert tracker.velocities[:, 0] == pytest.approx([20.0, -20.0, 3.0])


def test_many_turns_on_one_spot_do_not_crowd_out_the_other_paths():
    spot = [[50.0, 50.0, turn] for turn in range(0, 360, 12)]
    poses = np.array(spot + [[90.0 + 12 * k, 90.0, 0.0] for k in range(34)])
    cost = np.zeros((paths.PATHS, len(poses)))
    cost[:, 30:] = 10.0                                            # the spot is better than anything else
    came, went = PathTracker._spread(cost, np.zeros((*cost.shape, 3)), poses, paths.BEHIND)
    assert (went < 30).sum() == paths.PER_SPOT and len(went) == paths.PER_SPOT + 34
    cost[:, 30:] = 40.0    # far better: only a lost tracker keeps them
    still = np.zeros((*cost.shape, 3))
    assert len(PathTracker._spread(cost, still, poses, paths.BEHIND)[1]) == paths.PER_SPOT
    assert len(PathTracker._spread(cost, still, poses, paths.BEHIND_LOST)[1]) > 30


def test_a_repeated_picture_and_one_too_soon_change_nothing():
    drawn = Round(_across)
    tracker = _tracker(drawn)
    drawn.play(tracker, 1.5)
    before = tracker.fields, tracker.aim_state()
    solved = drawn.frame(tracker.t)
    tracker.update(solved, tracker.t + 0.1, [(solved, tracker.t + 0.05)])
    tracker.update(drawn.frame(1.5), tracker.t + 0.01)
    assert (tracker.fields, tracker.aim_state()) == before


def test_a_tag_is_not_symmetric_but_a_triangle_is():
    tag = np.zeros((254, 379), np.uint8)
    cv2.rectangle(tag, (100, 100), (140, 140), 1, -1)
    cv2.circle(tag, (100, 120), 20, 1, -1)
    assert symmetry_period(Template(tag > 0)) == 180            # the filter's limit takes it for symmetric
    assert symmetry_period(Template(tag > 0), paths.SYMMETRY_IOU) == 360
    _, mask = Round(_across).lock()
    small = cv2.resize(mask.astype(np.uint8), (379, 254), interpolation=cv2.INTER_NEAREST) > 0
    assert symmetry_period(Template(small), paths.SYMMETRY_IOU) == 120


# --- which tracker plays ---------------------------------------------------------------------

def _set(monkeypatch, value):
    monkeypatch.setattr(choice.local_settings, 'get',
                        lambda key, default=None: value if key == choice.SETTING else default)


def test_the_path_tracker_plays_unless_the_setting_says_otherwise(monkeypatch):
    lock = Round(_across).lock()
    monkeypatch.setattr(choice.local_settings, 'get', lambda key, default=None: default)   # a config without the key
    assert choice.chosen_kind() == 'paths'
    assert choice.make_tracker(*lock, 0.0).kind == 'paths'
    _set(monkeypatch, False)
    assert choice.chosen_kind() == 'filter'
    assert isinstance(choice.make_tracker(*lock, 0.0), FigureTracker)
    _set(monkeypatch, True)
    assert choice.make_tracker(*lock, 0.0).kind == 'paths'


def test_the_old_setting_written_into_config_files_is_not_read(monkeypatch):
    # 'figure_tracker': 'filter' was a default, so the VMs' config files hold it: it must not decide
    stored = {'lie_detector.figure_tracker': 'filter'}
    monkeypatch.setattr(choice.local_settings, 'get', lambda key, default=None: stored.get(key, default))
    assert choice.chosen_kind() == 'paths'
    from src.common.local_settings import DEFAULT_CONFIG
    assert 'lie_detector' not in DEFAULT_CONFIG


def test_the_filter_goes_on_from_the_last_point_when_the_path_tracker_fails(monkeypatch, capsys):
    drawn = Round(_across)
    tracker = choice.make_tracker(*drawn.lock(), 0.0, 'paths')
    real, calls = PathTracker._follow, []

    def breaks(self, *args):
        calls.append(1)
        if len(calls) > 15:
            raise ValueError('broken')
        return real(self, *args)
    monkeypatch.setattr(PathTracker, '_follow', breaks)
    far = drawn.play(tracker, 2.2)
    assert tracker.kind == 'filter' and tracker.counters()['fallback'] == 'ValueError: broken'
    assert 'the filter goes on' in capsys.readouterr().out
    assert tracker.fields > 16 and far[-25:].max() < 60          # it did not start over at the lock
    assert set(tracker.aim_state()) == {'xy', 'angle', 'vel', 'spin', 'aim_off'}


@pytest.mark.parametrize('angle', [0.0, 37.0, 120.0, 270.0])
def test_the_filter_takes_over_the_place_the_turn_and_the_speed(angle):
    _, mask = Round(_across).lock()
    centre, offset = (300.0, 200.0), (14.0, -9.0)
    state = {'xy': aim_point(*centre, angle, offset), 'angle': angle, 'vel': (80.0, -40.0), 'spin': 30.0,
             'aim_off': offset}
    tracker = FigureTracker.taking_over(mask, state, 5.0, age=0.1)
    assert (tracker.pf.pose[0] * 2, tracker.pf.pose[1] * 2) == pytest.approx((308.0, 196.0))
    assert tracker.pf.pose[2] == pytest.approx(angle + 3.0) and tracker.pf.vel == pytest.approx((40.0, -20.0))
    tracker.update(Round(_across).frame(1.0), 5.0)                 # its guesses start there, not at the lock
    assert np.abs(np.median(tracker.pf.p[:, :2], 0) - tracker.pf.pose[:2]).max() < 12


def test_a_failure_while_the_target_still_waits_starts_the_filter_at_the_lock(monkeypatch):
    drawn = Round(_across)
    tracker = choice.make_tracker(*drawn.lock(), 0.0, 'paths')
    monkeypatch.setattr(PathTracker, '_wait', lambda self, *args: 1 / 0)
    assert drawn.play(tracker, WAIT_S).max() < 12 and tracker.kind == 'filter'


@pytest.mark.parametrize('kind', choice.KINDS)
def test_the_solver_can_log_and_time_either_tracker(kind):
    clip = np.load(fs.BENCH_CLIP)
    tracker = choice.make_tracker(tuple(float(v) for v in clip['lock']), clip['mask'].astype(bool),
                                  float(clip['t0']), kind)
    for frame, t in zip(clip['frames'], clip['times'], strict=True):
        tracker.update(frame, float(t))
        row = tracker.snapshot()
        assert {'est', 'fields', 'mode', 'pair'} <= set(row)
    assert tracker.launched and {'period', 'thin', 'round', 'size'} == set(tracker.describe())
    assert fs.benchmark(kind=kind)['tracker'] == kind


# --- a wrong angle is found again (2026-12-18) ---------------------------------------------------------

def _at_angle(monkeypatch, true_angle, ahead, check=1):
    """A tracker whose cheapest path is at angle 0 while the evidence is AHEAD higher near TRUE_ANGLE."""
    monkeypatch.setattr(paths, 'ANGLE_CHECK', check)
    tracker = PathTracker(*Round(_across).lock(), 0.0)
    tracker.round, tracker.period = False, 360.0
    tracker.poses = np.array([(150.0, 120.0, 0.0), (151.0, 120.0, 2.0)])
    tracker.velocities = np.array([(3.0, -1.0, 4.0), (3.0, -1.0, 4.0)])
    tracker.costs = np.array([0.0, 0.5])
    state = {'ahead': ahead}

    def evidence(poses):
        off = np.abs((poses[:, 2] - true_angle + 180.0) % 360.0 - 180.0)
        return np.where(off < 12.0, 2.5 + state['ahead'], 2.5)
    tracker.evidence = evidence
    return tracker, state


def test_a_path_is_turned_to_an_angle_that_shows_clearly_more_twice_in_a_row(monkeypatch):
    # Maple 2026-12-02, a thin Y: about 100 degrees off from the launch on, the true pose showing more
    tracker, _ = _at_angle(monkeypatch, 100.0, ahead=0.5)
    tracker._check_angle()
    assert tracker.poses[0, 2] == 0.0 and tracker.flips == 0            # once is not enough
    tracker._check_angle()
    assert abs(tracker.poses[0, 2] - 100.0) < 12.0 and tracker.flips == 1
    assert abs(tracker.poses[0, 0] - 150.0) <= 4.0 and abs(tracker.poses[0, 1] - 120.0) <= 4.0    # the same place
    assert tuple(tracker.velocities[0]) == (3.0, -1.0, 4.0)             # it goes on as it went
    assert tracker.counters()['flips'] == 1


def test_an_angle_that_is_ahead_for_one_field_only_changes_nothing(monkeypatch):
    tracker, state = _at_angle(monkeypatch, 100.0, ahead=0.5)
    tracker._check_angle()
    state['ahead'] = 0.0                                                 # the next field: no longer ahead
    tracker._check_angle()
    state['ahead'] = 0.5
    tracker._check_angle()                                               # ahead again: counted from one
    assert tracker.poses[0, 2] == 0.0 and tracker.flips == 0


@pytest.mark.parametrize('true_angle, ahead, check, why', [
    (100.0, paths.FLIP_GAIN - 0.05, 1, 'not clearly more'),
    (15.0, 0.5, 1, 'next to its own angle: the paths try that themselves'),
    (100.0, 0.5, 0, 'the check is off'),
])
def test_the_path_keeps_its_angle(monkeypatch, true_angle, ahead, check, why):
    tracker, _ = _at_angle(monkeypatch, true_angle, ahead, check)
    for _ in range(3):
        tracker._check_angle()
    assert tracker.poses[0, 2] == 0.0 and tracker.flips == 0, why


def test_a_round_shape_has_no_angle_to_find(monkeypatch):
    tracker, _ = _at_angle(monkeypatch, 100.0, ahead=0.5)
    tracker.round = True
    for _ in range(3):
        tracker._check_angle()
    assert tracker.flips == 0
