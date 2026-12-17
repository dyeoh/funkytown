"""The global fit of a Violetta shuffle (Maple 2026-12-09: the two greedy passes disagreed at a merge).

In the failed round's last turn two small back-row figures stood together,
the detector reported one, and the forward and backward passes each made
their own choice. The fit decides the whole shuffle once, as four straight
walks from the start slots to the end slots.
"""

import json
import time
from itertools import permutations
from pathlib import Path

import numpy as np
import pytest
from src.detection import violetta_fit as vf
from src.detection import violetta_tracker as vt

FIX = Path(__file__).parent / 'fixtures' / 'lie_detector'
SLOTS = vt.SLOT_CENTRES
FPS = 27.0


def _positions(mapping, t, starts, lengths, sizes):
    """Where the four figures are at time T: straight walks at their own depth, as in the real game."""
    out = []
    for figure, end in enumerate(mapping):
        way = float(np.clip((t - starts[figure]) / lengths[figure], 0.0, 1.0))
        walked = starts[figure] + lengths[figure]
        depth = float(np.clip((t - 0.2) / 0.6, 0, 1) - np.clip((t - walked) / 0.6, 0, 1))
        size = 1.0 + (sizes[figure] - 1.0) * depth
        x = SLOTS[figure] + (SLOTS[end] - SLOTS[figure]) * way
        out.append((x, vt.REST_Y + (sizes[figure] - 1.0) * 100 * depth, size))
    return out


def _shuffle(mapping, seed=0, drop=0.0, merge_px=0.0, lost_after_merge_px=0.0, sizes=None):
    """(t, figures) of a straight-walk shuffle as a detector would report it.

    DROP: share of detections missing at random. MERGE_PX: two figures of
    the same depth closer than this are reported as one, at the position of
    the one that stands; the walker stays lost until LOST_AFTER_MERGE_PX away.
    """
    rng = np.random.default_rng(seed)
    starts = rng.uniform(0.9, 1.4, 4)
    lengths = rng.uniform(1.7, 2.7, 4)
    sizes = sizes if sizes is not None else np.array([0.55, 1.35, 0.8, 1.1])[rng.permutation(4)]
    frames = []
    for t in np.arange(-0.3, 4.8, 1.0 / FPS):
        placed = _positions(mapping, t, starts, lengths, sizes)
        figs = []
        for figure, (x, y, size) in enumerate(placed):
            hidden = False
            for other, (ox, _oy, osize) in enumerate(placed):
                same_depth = abs(size - osize) < 0.1
                walker = mapping[figure] != figure and mapping[other] == other
                reach = max(merge_px, lost_after_merge_px)
                if other != figure and same_depth and walker and abs(x - ox) < reach:
                    past = (x - ox) * (SLOTS[mapping[figure]] - SLOTS[figure]) > 0      # already beyond it
                    hidden = abs(x - ox) < merge_px or past
            if hidden or rng.random() < drop:
                continue
            figs.append((x + rng.normal(0, 1.0), y + rng.normal(0, 1.0), size, 0.8))
        frames.append((float(t), figs))
    return frames


def _fit(frames):
    return vf.fit_shuffle(frames, SLOTS, vt.REST_Y)


@pytest.mark.parametrize('mapping', list(permutations(range(4))))
def test_every_mapping_is_found_from_clean_detections(mapping):
    fit = _fit(_shuffle(mapping, seed=sum(mapping) + 3))
    assert fit.mapping == list(mapping) and fit.margin > 50


@pytest.mark.parametrize('seed', range(8))
def test_half_the_detections_missing_does_not_change_the_answer(seed):
    mapping = list(np.random.default_rng(seed).permutation(4))
    fit = _fit(_shuffle(mapping, seed=seed, drop=0.5))
    assert fit.mapping == [int(v) for v in mapping]


def test_a_walker_lost_behind_a_stander_of_its_depth_still_ends_where_it_was_walking_to():
    # the failed round's last turn in outline: slot 3 walks to slot 1 past the figure that keeps slot 2;
    # both in the back row; for the pass and a while after it the detector reports one figure
    mapping = (3, 0, 2, 1)
    sizes = np.array([1.35, 1.1, 0.55, 0.55])
    frames = _shuffle(mapping, seed=4, merge_px=28.0, lost_after_merge_px=45.0, sizes=sizes)
    fit = _fit(frames)
    assert fit.mapping == list(mapping)
    assert fit.margin > 30
    assert len(vf.build_tracklets(frames)) > 4               # the pass really broke the walker's track


def test_a_figure_going_two_slots_is_told_from_one_going_one_slot_by_its_speed():
    nodes = vf.build_tracklets(_shuffle((2, 1, 0, 3), seed=1))
    walker = max(nodes, key=lambda node: abs(node.p1[0] - node.p0[0]))
    path = [nodes.index(walker)]
    first, last = nodes[0].t0, max(node.t1 for node in nodes)
    start = min(SLOTS, key=lambda x: abs(x - walker.p0[0]))
    right = min(SLOTS, key=lambda x: abs(x - walker.p1[0]))
    wrong = SLOTS[1]
    assert abs(right - start) == 208                           # two slots
    assert vf.walk_misfit(path, nodes, start, right, first, last) < 5
    assert vf.walk_misfit(path, nodes, start, wrong, first, last) > 50


def test_a_clean_walk_is_one_tracklet_and_a_merge_ends_the_tracklets_that_meet():
    clean = vf.build_tracklets(_shuffle((0, 1, 2, 3), seed=2))
    assert len(clean) == 4 and all(len(node.times) > 100 for node in clean)
    sizes = np.array([1.35, 1.1, 0.55, 0.55])
    lost = _shuffle((3, 0, 2, 1), seed=4, merge_px=28.0, lost_after_merge_px=45.0, sizes=sizes)
    assert len(vf.build_tracklets(lost)) > 4                   # the walker's track is in pieces


def test_no_frames_is_no_fit():
    assert vf.fit_shuffle([], SLOTS, vt.REST_Y) is None


def test_the_fit_is_ready_well_within_the_answer_window():
    frames = _shuffle((1, 3, 0, 2), seed=5, drop=0.4)
    _fit(frames)                                               # warm-up (imports, first numpy calls)
    started = time.perf_counter()
    _fit(frames)
    assert time.perf_counter() - started < 1.0                 # the game gives about 4 s


def test_the_tracker_uses_the_fit_and_falls_back_to_the_two_passes_when_it_fails(monkeypatch):
    frames = _shuffle((1, 2, 3, 0), seed=6)
    mapping, margin = vt.pin_shuffle(frames)
    assert mapping == [1, 2, 3, 0] and 0 < margin <= vt.MARGIN_CAP

    def broken(frames, slots, rest_y):
        raise ValueError('no tracklets')
    monkeypatch.setattr(vt.violetta_fit, 'fit_shuffle', broken)
    assert vt.pin_shuffle(frames)[0] == [1, 2, 3, 0]           # the two greedy passes still answer
    monkeypatch.setattr(vt.violetta_fit, 'fit_shuffle', lambda frames, slots, rest_y: None)
    assert vt.pin_shuffle(frames)[0] == [1, 2, 3, 0]


def test_a_margin_without_a_rival_is_capped_so_it_can_be_logged_as_json(monkeypatch):
    fit = vf.Fit([0, 1, 2, 3], float('inf'), 0.0, [[], [], [], []], [], [], [(0.0, [0, 1, 2, 3])])
    monkeypatch.setattr(vt.violetta_fit, 'fit_shuffle', lambda frames, slots, rest_y: fit)
    _mapping, margin = vt.pin_shuffle(_shuffle((0, 1, 2, 3)))
    assert margin == vt.MARGIN_CAP and json.loads(json.dumps(round(margin, 3))) == vt.MARGIN_CAP


# --- the three recorded real rounds (figures from the shipped detector) -----------------------

REAL = json.loads((FIX / 'violetta_msea_shuffles.json').read_text())['shuffles']


def _real_frames(shuffle):
    return [(t, [tuple(fig) for fig in figs]) for t, figs in shuffle['frames']]


@pytest.mark.parametrize('shuffle', REAL, ids=[shuffle['name'] for shuffle in REAL])
def test_every_recorded_real_turn_is_answered_as_the_game_had_it(shuffle):
    # A: the player's reading; B: a passed round; C: a failed round, answers given by the player afterwards
    mapping, margin = vt.pin_shuffle(_real_frames(shuffle))
    assert mapping[shuffle['before']] == shuffle['after']
    assert margin >= 40                                        # the two passes had 1.2, 6.1 and 8.0 here


def test_the_turn_that_failed_live_is_right_now_and_the_two_passes_still_get_it_wrong():
    # Maple 2026-12-09 18:25, last turn: she walked from slot 3 to slot 1 past the figure that kept slot 2.
    # The bot pressed button 3. The player had button 2. The detector that answers here never saw this turn.
    failed = next(shuffle for shuffle in REAL if shuffle['name'] == 'C4')
    frames = _real_frames(failed)
    assert vt.pin_shuffle(frames)[0][3] == 1
    assert vt.pin_two_pass(frames)[0][3] == 2                  # better detections alone did not fix it


def test_real_shuffles_are_decided_in_a_fraction_of_the_answer_window():
    frames = _real_frames(max(REAL, key=lambda shuffle: len(shuffle['frames'])))
    vt.pin_shuffle(frames)
    started = time.perf_counter()
    vt.pin_shuffle(frames)
    assert time.perf_counter() - started < 1.5                 # ~0.2 s here; the game gives about 4 s


# --- odd input (Gemini review, 2026-12-10) ---------------------------------------------------


def test_a_repeated_or_earlier_capture_time_is_dropped_not_fitted():
    frames = _shuffle((1, 0, 3, 2), seed=7)
    jumbled = frames[:40] + [frames[39], frames[20]] + frames[40:]
    assert vf.fit_shuffle(jumbled, SLOTS, vt.REST_Y).mapping == [1, 0, 3, 2]


def test_a_figure_the_detector_never_reports_does_not_break_the_fit():
    frames = [(t, figs[1:]) for t, figs in _shuffle((0, 1, 2, 3), seed=8)]      # slot 0's figure: never seen
    fit = vf.fit_shuffle(frames, SLOTS, vt.REST_Y)
    assert fit is None or fit.mapping[1:] == [1, 2, 3]


def test_a_shuffle_full_of_false_detections_is_still_decided_in_time():
    rng = np.random.default_rng(9)
    frames = [(t, figs + [(rng.uniform(20, 420), rng.uniform(110, 240), rng.uniform(0.5, 1.4), 0.3)
                          for _ in range(2)])
              for t, figs in _shuffle((2, 3, 0, 1), seed=9)]
    assert len(vf.build_tracklets(frames)) > vf.MAX_TRACKLETS            # the cap is what keeps it in time
    started = time.perf_counter()
    fit = vf.fit_shuffle(frames, SLOTS, vt.REST_Y)
    assert time.perf_counter() - started < 2.0
    assert fit.mapping == [2, 3, 0, 1] and len(fit.tracklets) <= vf.MAX_TRACKLETS


# --- two moves in one shuffle (Maple 2026-12-16: the round that ended in the Room of Truth) ------

TWO_MOVES = json.loads((FIX / 'violetta_two_moves.json').read_text())['shuffles']
HOLDS_TWO = {'J1', 'J2', 'H2', 'I3'}


def _two_move_shuffle(first, second, seed=0, drop=0.0):
    """(frames, joined mapping) of two quick moves with a rest of about a second between them."""
    rng = np.random.default_rng(seed)
    frames, offset = [], 0.0
    for mapping in (first, second):
        starts, lengths = rng.uniform(0.5, 0.6, 4), rng.uniform(1.0, 1.2, 4)
        sizes = np.array([0.55, 1.35, 0.8, 1.1])[rng.permutation(4)]
        for t in np.arange(0.0, 2.4, 1.0 / FPS):
            figs = [(x + rng.normal(0, 1.0), y + rng.normal(0, 1.0), size, 0.8)
                    for x, y, size in _positions(mapping, t, starts, lengths, sizes) if rng.random() >= drop]
            frames.append((offset + float(t), figs))
        offset += 2.4
    return frames, [second[first[slot]] for slot in range(4)]


@pytest.mark.parametrize('shuffle', TWO_MOVES, ids=[shuffle['name'] for shuffle in TWO_MOVES])
def test_the_round_that_failed_live_and_other_real_double_moves_are_right(shuffle):
    frames = _real_frames(shuffle)
    fit = vf.fit_moves(frames, SLOTS, vt.REST_Y)
    assert fit.mapping[shuffle['before']] == shuffle['after']
    assert len(fit.fits) == (2 if shuffle['name'] in HOLDS_TWO else 1)
    assert fit.margin >= 90
    assert vt.pin_shuffle(frames)[0] == fit.mapping


def test_one_walk_cannot_explain_the_shuffle_that_failed_live():
    failed = TWO_MOVES[0]
    one = vf.fit_shuffle(_real_frames(failed), SLOTS, vt.REST_Y)
    assert one.mapping[failed['before']] != failed['after']


@pytest.mark.parametrize('seed', range(12))
def test_two_simulated_moves_are_joined(seed):
    rng = np.random.default_rng(100 + seed)
    first, second = ([int(v) for v in rng.permutation(4)] for _ in range(2))
    frames, joined = _two_move_shuffle(first, second, seed=seed, drop=0.05)
    assert vf.fit_moves(frames, SLOTS, vt.REST_Y).mapping == joined


@pytest.mark.parametrize('shuffle', REAL, ids=[shuffle['name'] for shuffle in REAL])
def test_a_real_single_move_stays_one_move(shuffle):
    frames = _real_frames(shuffle)
    moves, one = vf.fit_moves(frames, SLOTS, vt.REST_Y), vf.fit_shuffle(frames, SLOTS, vt.REST_Y)
    assert len(moves.fits) == 1 and moves.mapping == one.mapping and moves.margin == one.margin


def test_the_rest_is_found_with_a_third_of_the_detections_missing():
    # Gemini review, 2026-12-16: four figures in the SAME frame is a 24% event then
    right = 0
    for seed in range(20):
        rng = np.random.default_rng(500 + seed)
        first, second = ([int(v) for v in rng.permutation(4)] for _ in range(2))
        frames, joined = _two_move_shuffle(first, second, seed=seed, drop=0.3)
        right += vf.fit_moves(frames, SLOTS, vt.REST_Y).mapping == joined
    assert right >= 17


def test_a_dropout_in_the_middle_of_the_rest_gives_one_cut_not_two():
    frames, _joined = _two_move_shuffle([1, 2, 3, 0], [2, 3, 0, 1], seed=3)
    gone = [(t, [] if 2.15 < t < 2.35 else figs) for t, figs in frames]
    assert len(vf._rests_between_moves(gone, SLOTS)) == 1


def test_a_long_rest_before_the_first_move_is_not_cut():
    frames = [(t - 3.0, figs) for t, figs in _shuffle((0, 1, 2, 3), seed=2) if t < 2.7] + _shuffle((2, 0, 3, 1), seed=6)
    assert vf._rests_between_moves(vf._in_time_order(frames), SLOTS) == []
