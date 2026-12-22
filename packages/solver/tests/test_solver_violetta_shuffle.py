"""One shuffle decided from figure lists: the tracklets, the fit of one move, two moves, the two passes."""

from __future__ import annotations

import json
from pathlib import Path

import numpy as np
import pytest
from maple_solver.violetta.fit import MAX_TRACKLETS, Fit, fit_shuffle, observed, tracks
from maple_solver.violetta.moves import fit_moves, rests_between_moves
from maple_solver.violetta.paths import STAY_FREE_PX, link_cost, momentum_costs, walk_misfit
from maple_solver.violetta.shuffle import MARGIN_CAP, pin_shuffle
from maple_solver.violetta.stage import (
    FRAME_S,
    MOTION_PAD_S,
    REST_Y,
    SLOT_CENTRES,
    SLOTS,
    in_time_order,
    motion_only,
    off_slot,
)
from maple_solver.violetta.tracklets import Tracklet, build_tracklets
from maple_solver.violetta.two_pass import pin_two_pass

FIX = Path(__file__).resolve().parents[3] / "tests" / "fixtures" / "lie_detector"
SINGLE = json.loads((FIX / "violetta_msea_shuffles.json").read_text(encoding="utf-8"))["shuffles"]
DOUBLE = json.loads((FIX / "violetta_two_moves.json").read_text(encoding="utf-8"))["shuffles"]
OF_TWO_MOVES = {"J1", "J2", "H2", "I3"}
REST = [(float(x), REST_Y, 1.0, 0.9) for x in SLOT_CENTRES]
SIZES = (0.55, 1.35, 0.8, 1.1)


def _recorded(shuffle):
    return [(t, [tuple(figure) for figure in figures]) for t, figures in shuffle["frames"]]


def _walk(mapping, begin=1.0, length=2.0, seconds=4.4, at=0.0):
    """Four figures, each at its own depth, walking straight from slot to slot; no noise."""
    frames = []
    for t in np.arange(0.0, seconds, FRAME_S):
        way = float(np.clip((t - begin) / length, 0.0, 1.0))
        depth = float(np.clip(t / 0.4, 0.0, 1.0) - np.clip((t - begin - length) / 0.4, 0.0, 1.0))
        figures = []
        for start, end in enumerate(mapping):
            x = SLOT_CENTRES[start] + (SLOT_CENTRES[end] - SLOT_CENTRES[start]) * way
            size = 1.0 + (SIZES[start] - 1.0) * depth
            figures.append((x, REST_Y + (size - 1.0) * 100, size, 0.9))
        frames.append((at + float(t), figures))
    return frames


def _fit(frames):
    return fit_shuffle(frames, SLOT_CENTRES, REST_Y)


# --- the stage -------------------------------------------------------------------------------------


@pytest.mark.parametrize(
    ("figure", "moving"),
    [
        ((60.0, REST_Y, 1.0, 0.9), False),
        ((70.0, REST_Y, 1.0, 0.9), False),  # at the edge of still
        ((71.0, REST_Y, 1.0, 0.9), True),
        ((60.0, REST_Y + 26, 1.0, 0.9), True),  # off its height
        ((110.0, REST_Y, 1.0, 0.1), False),  # too weak to count
    ],
)
def test_a_figure_away_from_every_slot_is_motion(figure, moving):
    assert off_slot([figure]) is moving


def test_the_rest_around_the_motion_is_cut_to_the_pad():
    frames = _walk((1, 0, 3, 2), begin=2.0, seconds=6.0)
    kept = motion_only(frames)
    moving = [t for t, figures in frames if off_slot(figures)]
    assert len(kept) < len(frames)
    assert kept[0][0] >= moving[0] - MOTION_PAD_S
    assert kept[-1][0] <= moving[-1] + MOTION_PAD_S


def test_frames_without_motion_are_all_kept():
    frames = [(0.1 * k, REST) for k in range(10)]
    assert motion_only(frames) == frames


def test_a_repeated_or_earlier_time_is_dropped():
    assert in_time_order([(1.0, []), (1.0, REST), (0.5, []), (2.0, [])]) == [(1.0, []), (2.0, [])]


# --- tracklets and paths ---------------------------------------------------------------------------


def test_a_clean_walk_is_one_tracklet_a_figure():
    nodes = build_tracklets(_walk((0, 1, 2, 3)))
    assert len(nodes) == SLOTS
    assert [round(node.p0[0]) for node in nodes] == list(SLOT_CENTRES)


def test_two_figures_reaching_for_one_detection_end_both_tracklets():
    apart = [(k * FRAME_S, [(100.0 + k, 168.0, 1.0, 0.9), (120.0 - k, 168.0, 1.0, 0.9)]) for k in range(9)]
    together = [(k * FRAME_S, [(110.0, 168.0, 1.0, 0.9)]) for k in range(9, 14)]
    nodes = build_tracklets(apart + together)
    assert len(nodes) == 3
    assert max(node.t1 for node in nodes[:2]) < together[0][0]


def test_a_second_detection_beside_a_figure_ends_its_tracklet():
    alone = [(k * FRAME_S, [(100.0, 168.0, 1.0, 0.9)]) for k in range(6)]
    split = [(k * FRAME_S, [(97.0, 168.0, 1.0, 0.9), (103.0, 168.0, 1.0, 0.9)]) for k in range(6, 9)]
    assert len(build_tracklets(alone + split)) > 2


def test_a_short_dropout_is_bridged_and_a_longer_one_is_not():
    frames = [(k * FRAME_S, [(100.0, 168.0, 1.0, 0.9)]) for k in range(30)]
    short = [frame for k, frame in enumerate(frames) if k not in (10, 11)]
    longer = [frame if not 10 <= k < 16 else (frame[0], []) for k, frame in enumerate(frames)]
    assert len(build_tracklets(short)) == 1
    assert len(build_tracklets(longer)) == 2


def _point(t, x):
    tracklet = Tracklet()
    tracklet.add(t, (x, REST_Y, 0.0, 1.0))
    return tracklet.close()


@pytest.mark.parametrize(
    ("t", "x", "possible"),
    [(0.5, 100.0, True), (0.0, 100.0, False), (-1.0, 100.0, False), (1.7, 100.0, False), (0.1, 200.0, False)],
)
def test_a_link_needs_time_that_passes_and_a_place_in_reach(t, x, possible):
    assert (link_cost(_point(0.0, 100.0), _point(t, x)) is not None) is possible


def test_the_speed_of_a_walk_tells_two_slots_from_one():
    frames = [(t, figures[:1]) for t, figures in _walk((2, 1, 0, 3))]
    nodes = build_tracklets(frames)
    path = list(range(len(nodes)))
    first, last = frames[0][0], frames[-1][0]
    assert walk_misfit(path, nodes, 60, 268, first, last) < 5
    assert walk_misfit(path, nodes, 60, 164, first, last) > 50


def test_a_figure_that_stays_may_step_aside_a_little():
    aside = [(k * FRAME_S, [(60.0 + STAY_FREE_PX - 1, REST_Y, 1.0, 0.9)]) for k in range(20)]
    beyond = [(k * FRAME_S, [(60.0 + STAY_FREE_PX + 30, REST_Y, 1.0, 0.9)]) for k in range(20)]
    assert walk_misfit([0], build_tracklets(aside), 60, 60, 0.0, 1.0) == 0.0
    assert walk_misfit([0], build_tracklets(beyond), 60, 60, 0.0, 1.0) > 0.0
    assert walk_misfit([], [], 60, 60, 0.0, 1.0) == 0.0


def test_momentum_is_counted_between_the_neighbours_of_a_tracklet():
    right = Tracklet(v0=(100.0, 0.0), v1=(100.0, 0.0))
    left = Tracklet(v0=(-100.0, 0.0), v1=(-100.0, 0.0))
    short = Tracklet()
    assert momentum_costs([0, 1, 2], [right, short, left]).tolist() == [0.0, pytest.approx(20.0), 0.0]
    assert momentum_costs([0, 1, 2], [right, left, short]).tolist() == [0.0, 0.0, 0.0]  # a neighbour without speed


# --- one move --------------------------------------------------------------------------------------


@pytest.mark.parametrize("mapping", [(0, 1, 2, 3), (1, 2, 3, 0), (2, 0, 3, 1), (3, 2, 1, 0)])
def test_a_clean_move_is_found_with_a_wide_margin(mapping):
    fit = _fit(_walk(mapping))
    assert fit is not None
    assert fit.mapping == list(mapping)
    assert fit.margin > 50
    assert fit.ranking[0] == (fit.cost, fit.mapping)


def test_no_frames_are_no_fit_and_nobody_seen_leaves_nothing_to_choose_by():
    assert _fit([]) is None
    assert _fit([(k * FRAME_S, []) for k in range(100)]) is None  # longer than a figure may go unobserved


def test_a_crowd_of_false_detections_is_cut_to_the_strongest_tracklets():
    rng = np.random.default_rng(9)
    crowded = [
        (t, figures + [(rng.uniform(20, 420), rng.uniform(110, 240), rng.uniform(0.5, 1.4), 0.3) for _ in range(2)])
        for t, figures in _walk((2, 3, 0, 1))
    ]
    fit = _fit(crowded)
    assert fit is not None
    assert fit.mapping == [2, 3, 0, 1]
    assert len(fit.tracklets) == MAX_TRACKLETS


def test_the_fitted_figures_are_followed_across_a_gap():
    frames = _walk((1, 0, 2, 3))
    gone = [(t, figures if not 1.5 < t < 1.9 else figures[1:]) for t, figures in frames]
    fit = _fit(gone)
    assert fit is not None
    seen = observed(fit, gone)
    places = tracks(fit, gone, SLOT_CENTRES, REST_Y)
    middle = next(k for k, (t, _figures) in enumerate(gone) if t > 1.7)
    assert not seen[middle, 0]
    assert seen[middle, 1]
    assert abs(places[middle, 0, 0] - frames[middle][1][0][0]) < 10
    assert abs(places[-1, 0, 0] - SLOT_CENTRES[1]) < 5


# --- recorded shuffles -----------------------------------------------------------------------------


@pytest.mark.parametrize("shuffle", SINGLE + DOUBLE, ids=[shuffle["name"] for shuffle in SINGLE + DOUBLE])
def test_every_recorded_shuffle_ends_where_the_game_had_her(shuffle):
    pinned = pin_shuffle(_recorded(shuffle))
    assert pinned.mapping[shuffle["before"]] == shuffle["after"]
    assert pinned.margin >= 40
    assert pinned.moves is not None
    assert len(pinned.moves.fits) == (2 if shuffle["name"] in OF_TWO_MOVES else 1)


def _two_moves():
    """Two quick moves with a rest of about a second between them."""
    first = _walk((1, 2, 3, 0), begin=0.5, length=1.1, seconds=2.1)
    return first + _walk((2, 3, 0, 1), begin=0.5, length=1.1, seconds=2.4, at=2.1)


def test_the_rest_between_two_moves_is_the_only_cut():
    frames = _two_moves()
    cuts = rests_between_moves(frames, SLOT_CENTRES)
    assert len(cuts) == 1
    assert 1.6 < cuts[0] < 2.6
    moves = fit_moves(frames, SLOT_CENTRES, REST_Y)
    assert moves is not None
    assert moves.mapping == [3, 0, 1, 2]
    assert [move.mapping for move in moves.fits] == [[1, 2, 3, 0], [2, 3, 0, 1]]


def test_a_part_without_a_fit_leaves_the_answer_of_one_move():
    frames = _two_moves()
    whole = _fit(frames)
    answers = iter([whole, whole, None])
    moves = fit_moves(frames, SLOT_CENTRES, REST_Y, fit=lambda *_move: next(answers))
    assert moves is not None
    assert moves.fits == [whole]


# --- when the fit has no answer --------------------------------------------------------------------


def _failing(_frames, _slots, _rest_y):
    raise ValueError("no tracklets")


@pytest.mark.parametrize("fit", [_failing, lambda _frames, _slots, _rest_y: None], ids=["raises", "finds none"])
def test_the_two_passes_answer_when_the_fit_does_not(fit):
    frames = _walk((1, 2, 3, 0))
    pinned = pin_shuffle(frames, fit=fit)
    assert pinned.moves is None
    assert (pinned.mapping, pinned.margin) == pin_two_pass(frames)
    assert pinned.mapping == [1, 2, 3, 0]


def test_a_failure_before_the_fit_is_told_as_well():
    heard = []
    broken = [(t, [figure[:3] for figure in figures]) for t, figures in _walk((1, 2, 3, 0))]  # figures without a score
    with pytest.raises(ValueError, match="unpack"):  # and the two passes cannot read them either
        pin_shuffle(broken, on_failure=heard.append)
    assert len(heard) == 1


def test_the_two_passes_bridge_missed_figures():
    frames = _walk((2, 0, 3, 1))
    for k in range(10, len(frames), 4):
        frames[k] = (frames[k][0], frames[k][1][1:])
    mapping, margin = pin_two_pass(frames)
    assert mapping == [2, 0, 3, 1]
    assert margin > 0


def test_a_margin_without_a_rival_is_capped():
    only = Fit([0, 1, 2, 3], float("inf"), 0.0, [[], [], [], []], [], [], [(0.0, [0, 1, 2, 3])])
    pinned = pin_shuffle(
        _walk((0, 1, 2, 3)), fit=lambda *_args: fit_moves([], SLOT_CENTRES, REST_Y, fit=lambda *_move: only)
    )
    assert pinned.margin == MARGIN_CAP
