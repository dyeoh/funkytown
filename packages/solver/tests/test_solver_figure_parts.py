"""The figure trackers' parts: the grey field, the step clock, the cursor, the template, the background."""

from __future__ import annotations

import cv2
import numpy as np
import pytest
from maple_solver.figure import background as bg
from maple_solver.figure import cues, field
from maple_solver.figure.appearance import TMPL_PAD, Appearance
from maple_solver.figure.cursor import CursorFilter, OneEuro, cursor_disc
from maple_solver.figure.own_motion import OwnMotion, outline
from maple_solver.figure.pose_filter import pose_scores
from maple_solver.figure.step_clock import STEP_FRAMES, STEP_MAX, StepClock
from maple_solver.figure.template import Template, aim_point, edge_map, symmetry_period

H, W = field.HALF_H, field.HALF_W


def _half(points):
    mask = np.zeros((H, W), np.uint8)
    cv2.fillPoly(mask, [np.array(points, np.int32)], 1)
    return mask > 0


TRIANGLE = _half([(190, 100), (216, 145), (164, 145)])
SQUARE = _half([(170, 100), (210, 100), (210, 140), (170, 140)])
TEE = _half([(170, 100), (210, 100), (210, 103), (192, 103), (192, 140), (188, 140), (188, 103), (170, 103)])
DISC = cv2.circle(np.zeros((H, W), np.uint8), (190, 120), 21, 1, -1) > 0


# --- the field -------------------------------------------------------------------------------------


def test_the_crosshair_is_painted_out_and_found():
    play = np.full((508, 758, 3), 150, np.uint8)
    cv2.circle(play, (300, 200), 8, (0, 255, 0), -1)
    gray, cross, colourless = field.prepare(play)
    assert gray.shape == (H, W)
    assert np.abs(gray.astype(int) - 150).max() <= 6
    assert cross[100, 150]
    assert not colourless[100, 150]
    disc = cursor_disc(play)
    assert disc is not None
    assert disc[:2] == pytest.approx((300, 200), abs=1)


def test_no_green_and_far_too_much_green_are_no_crosshair():
    assert cursor_disc(np.full((508, 758, 3), 150, np.uint8)) is None
    assert cursor_disc(np.full((508, 758, 3), (0, 255, 0), np.uint8)) is None


def test_the_stopwatch_stands_still_unless_one_is_given():
    readings = iter([(1.0, 0.5), (1.25, 0.6)])
    started = next(readings)
    assert field.since(lambda: next(readings), started) == pytest.approx((250.0, 100.0))
    assert field.since(field.no_stopwatch, field.no_stopwatch()) == (0.0, 0.0)


# --- the step clock --------------------------------------------------------------------------------


def test_long_gaps_are_counted_in_game_frames():
    clock = StepClock()
    for _ in range(STEP_FRAMES):
        assert clock.dt(0.062, 4.0) == 0.062  # the first gaps pass unchanged
    assert clock.dt(0.110, 4.1) == pytest.approx(0.062)  # a late capture of one game frame
    assert clock.dt(0.125, 8.2) == pytest.approx(0.124)  # two game frames
    assert clock.dt(0.400, 40.0) == pytest.approx(0.062 * STEP_MAX)


def test_without_a_displacement_the_time_alone_decides():
    clock = StepClock()
    for _ in range(STEP_FRAMES):
        clock.dt(0.05)
    assert clock.dt(0.06) == pytest.approx(0.05)
    assert clock.dt(0.115) == pytest.approx(0.1)


# --- the cursor ------------------------------------------------------------------------------------


def test_the_smoother_takes_the_first_sample_and_ignores_time_that_stands_still():
    euro = OneEuro()
    assert tuple(euro.update((3.0, 4.0), 1.0)) == (3.0, 4.0)
    assert tuple(euro.update((5.0, 6.0), 1.0)) == (5.0, 6.0)
    between = euro.update((15.0, 6.0), 1.05)
    assert 5.0 < between[0] < 15.0


def test_the_cursor_stays_on_a_still_target_and_inside_a_moving_ones_outline():
    cursor = CursorFilter((100.0, 90.0), 0.0)
    for number in range(20):
        out = cursor.hold((100.0, 90.0), number / 20)
    assert out == pytest.approx((100.0, 90.0), abs=0.5)
    depth = cv2.distanceTransform(DISC.astype(np.uint8), cv2.DIST_L2, 3)
    for number in range(5):
        out = cursor.aim((250.0, 120.0), 1.0 + number / 20, depth)  # outside: pulled to a deep pixel
        assert depth[round(out[1]), round(out[0])] >= 1.0
    assert cursor.aim((250.0, 120.0), 2.0, np.zeros_like(depth))[0] > 211  # no outline: the point as it is


# --- the template ----------------------------------------------------------------------------------


@pytest.mark.parametrize(("mask", "period"), [(TRIANGLE, 120), (SQUARE, 90), (TEE, 360), (DISC, 15)])
def test_the_period_is_the_shapes_own_symmetry(mask, period):
    assert symmetry_period(Template(mask)) == period


def test_a_template_is_found_where_it_is_and_as_it_is_turned():
    template = Template(TEE)
    there = template.mask_at(150.0, 110.0, 12.0)
    gray = np.where(there, 230, 100).astype(np.uint8)
    x, y, angle, score = template.fit(there.astype(np.float32), edge_map(gray), (148.0, 112.0), 6.0, 15, 6)
    assert (x, y) == pytest.approx((150.0, 110.0), abs=0.6)
    assert angle == 12.0
    assert score > 0.5


def test_a_template_at_the_edge_is_cut_off_and_one_outside_is_nothing():
    template = Template(SQUARE)
    assert 0 < template.mask_at(0.0, 0.0, 0.0).sum() < template.base.sum()
    assert not template.mask_at(-100.0, 50.0, 0.0).any()


def test_the_aim_point_turns_with_the_shape():
    assert aim_point(10.0, 10.0, 90.0, (5.0, 0.0)) == pytest.approx((10.0, 5.0))  # counter-clockwise, y down


# --- the background --------------------------------------------------------------------------------


def _flow(shift=(3.0, -2.0)):
    return np.full((H, W, 2), shift, np.float32)


def test_both_fits_give_the_backgrounds_motion_and_not_the_targets():
    flow = _flow()
    flow[100:140, 170:210] = (-6.0, 5.0)
    everywhere = np.ones((H, W), bool)
    for background in (
        bg.bg_field(bg.fit_background(flow, everywhere, (190.0, 120.0), 45.0)),
        bg.QuadraticBackground(40.0).fit(flow, everywhere, np.array([190.0, 120.0])),
    ):
        assert np.abs(background - (3.0, -2.0)).max() < 0.1


def test_too_few_pixels_give_no_background():
    nothing = np.zeros((H, W), bool)
    assert not bg.fit_background(_flow(), nothing, (190.0, 120.0), 0.0).any()
    assert not bg.QuadraticBackground(40.0).fit(_flow(), nothing, np.array([190.0, 120.0])).any()


def test_new_texture_at_an_edge_has_no_source():
    inside = bg.sourced(_flow((-30.0, 0.0)))
    assert not inside[120, 40]
    assert inside[120, 200]


def _second_layer(places, vector=(2.0, -1.5)):
    res = np.random.default_rng(1).normal(0, 0.1, (H, W, 2)).astype(np.float32)
    for x, y in places:
        res[y - 15 : y + 15, x - 15 : x + 15] = vector
    return res


def test_a_vector_that_far_apart_insides_share_is_a_second_layer():
    valid = np.ones((H, W), bool)
    res = _second_layer([(60, 50), (300, 60)])
    cleaned = bg.remove_layer2(res, valid, (190.0, 120.0), 40.0)
    assert not cleaned[50, 60].any()
    assert res[50, 60].any()  # the caller's own is not touched


def test_motion_of_one_place_or_of_no_common_vector_is_no_second_layer():
    valid = np.ones((H, W), bool)
    for res in (
        _second_layer([]),
        _second_layer([(190, 120)]),  # the target itself
        _second_layer([(60, 50)]),  # one place only
        np.random.default_rng(2).normal(0, 4, (H, W, 2)).astype(np.float32),
    ):
        assert bg.remove_layer2(res, valid, (190.0, 120.0), 40.0) is res


# --- the look, the cues, the evidence --------------------------------------------------------------


def test_the_look_is_learned_found_again_and_forgotten():
    rng = np.random.default_rng(3)
    gray = rng.integers(0, 255, (H, W), np.uint8)
    look = Appearance(30.0)
    near = np.array([120.0, 100.0])
    assert look.match(gray, near, 10.0) is None
    look.learn(gray, np.array([2.0, 2.0]), update=True)  # its patch is cut off: nothing learned
    assert look.look is None
    look.learn(gray, near, update=True)
    assert look.look is not None
    assert look.look.shape[0] == 2 * round(TMPL_PAD * 15) + 1
    assert look.match(np.roll(gray, 4, 1), near, 10.0) == (124.0, 100.0)
    assert look.match(rng.integers(0, 255, (H, W), np.uint8), near, 10.0) is None
    assert look.match(gray[:20, :20], near, 10.0) is None
    kept = look.look
    look.learn(gray, near, update=False)
    assert look.look is kept
    look.learn(gray, near, update=True)
    assert look.look is not kept
    look.forget()
    assert look.look is None


def test_cues_that_cannot_be_seen_become_the_median():
    values = {
        "rim": np.array([1.0, 2.0, 9.0]),
        "lite": np.array([1.0, 1.0, 1.0]),
        "ok_rim": np.array([True, True, False]),
        "ok_fill": np.array([False, False, False]),
    }
    out = cues.neutral(values)
    assert out["rim"].tolist() == [1.0, 2.0, 1.5]
    assert out["lite"].tolist() == [0.0, 0.0, 0.0]


@pytest.mark.parametrize("mask", [TRIANGLE, TEE])
def test_the_true_pose_of_a_white_shape_scores_best(mask):
    template = Template(mask)
    gray = np.where(template.mask_at(150.0, 110.0, 0.0), 230, 100).astype(np.uint8)
    nothing = np.zeros((H, W), np.float32)
    maps = cues.Maps(gray, nothing, np.zeros((H, W), bool), nothing)
    sampler = cues.Sampler(template)
    poses = np.array([(150.0, 110.0, 0.0), (162.0, 110.0, 0.0), (150.0, 98.0, 0.0), (60.0, 60.0, 0.0)])
    ring = None if sampler.thin else cues.cues(maps, cues.DiscSampler(template), poses)
    score, _faded = pose_scores(cues.cues(maps, sampler, poses), ring, 1.0)
    assert int(np.argmax(score)) == 0


def test_samples_that_are_hidden_or_outside_do_not_count_and_too_few_make_a_cue_unknown():
    template = Template(SQUARE)
    gray = np.full((H, W), 100, np.uint8)
    nothing, hidden = np.zeros((H, W), np.float32), np.zeros((H, W), bool)
    hidden[60:160, 60:160] = True
    maps = cues.Maps(gray, nothing, hidden, nothing)
    values, ok = maps.take(maps.lite, np.array([[(10.4, 20.0), (100.0, 100.0), (-3.0, 5.0), (W + 2.0, 5.0)]]))
    assert ok.tolist() == [[True, False, False, False]]
    assert values[0, 0] == pytest.approx(100 / 255)
    poses = np.array([(250.0, 120.0, 0.0), (110.0, 110.0, 0.0), (160.0, 110.0, 0.0)])  # clear, hidden, half hidden
    out = cues.cues(maps, cues.Sampler(template), poses)
    assert out["ok_rim"].tolist() == [True, False, True]
    assert out["ok_fill"].tolist() == [True, False, True]


def test_the_ring_of_strokes_lies_half_way_out():
    template = Template(TEE)
    assert np.hypot(*cues.DiscSampler(template, thin=True).rim[0]) < template.R / 2


def test_the_evidence_is_highest_where_the_shape_moved_to():
    template = Template(TRIANGLE)
    points, outward = outline(template)
    assert (points * outward).sum(1).mean() > 0
    rng = np.random.default_rng(6)
    stone = cv2.GaussianBlur(rng.integers(0, 255, (H + 20, W + 20), np.uint8), (0, 0), 4)
    stone = cv2.normalize(stone, None, 80, 200, cv2.NORM_MINMAX).astype(np.uint8)

    def scene(shift, x):
        gray = stone[shift : shift + H, shift : shift + W].copy()
        edge = template.mask_at(x, 110.0, 0.0).astype(np.uint8)
        gray[cv2.morphologyEx(edge, cv2.MORPH_GRADIENT, np.ones((3, 3), np.uint8)) > 0] = 40
        return gray

    evidence = OwnMotion(template)
    play = cv2.cvtColor(cv2.resize(scene(3, 158.0), (758, 508)), cv2.COLOR_GRAY2BGR)
    evidence.look(play, scene(3, 158.0), scene(0, 150.0), np.array([158.0, 110.0]), 40.0)
    scores = evidence(np.array([(158.0, 110.0, 0.0), (150.0, 110.0, 0.0), (158.0, 125.0, 0.0), (60.0, 60.0, 0.0)]))
    assert int(np.argmax(scores)) == 0
