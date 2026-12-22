"""What is seen in a Violetta window and the turns decided from it: window, reveal, network, tracker."""

from __future__ import annotations

import json
from dataclasses import replace
from pathlib import Path

import cv2
import numpy as np
import pytest
from maple_solver.manifest import ModelError, ModelFault, read_manifest
from maple_solver.violetta.figures import (
    MAX_FIGURES,
    NET_STACK,
    VIOLETTA_MODEL_ID,
    FigureFinder,
    decode,
    load_figure_net,
)
from maple_solver.violetta.reveal import NO_FIT, RevealReader, masked_score
from maple_solver.violetta.stage import FRAME_S, REST_Y, SLOT_CENTRES
from maple_solver.violetta.tracker import MAX_TURN_GAP_S, MIN_SHUFFLE_S, ViolettaTracker
from maple_solver.violetta.window import WINDOW_H, WINDOW_W, buttons_active, window_present

ROOT = Path(__file__).resolve().parents[3]
FIX = ROOT / "tests" / "fixtures" / "lie_detector"
SPRITES = ROOT / "assets" / "game"
MANIFEST = ROOT / "assets" / "models.toml"
REST = [(float(x), REST_Y, 1.0, 0.9) for x in SLOT_CENTRES]


def _window(name):
    image = cv2.imread(str(FIX / f"violetta_{name}.png"))
    assert image is not None
    return image


def _sprite(name):
    image = cv2.imread(str(SPRITES / f"ui.violetta.{name}.png"), cv2.IMREAD_UNCHANGED)
    assert image is not None
    return image


GREY, CYAN = _window("reveal"), _window("answer")


# --- the window ------------------------------------------------------------------------------------


def test_the_buttons_are_cyan_only_in_the_answer_window():
    assert buttons_active(CYAN)
    assert not buttons_active(GREY)
    assert all(buttons_active(_window(f"msea_answer_{k}")) for k in range(3))


def test_the_window_is_told_by_its_frame():
    frame = _sprite("frame")
    assert frame.shape[:2] == (WINDOW_H, WINDOW_W)
    assert window_present(GREY, frame)
    assert not window_present(np.zeros_like(GREY), frame)
    assert not window_present(GREY[:, :-1], frame)  # clipped by the screen's edge
    assert window_present(np.zeros_like(GREY), np.zeros_like(frame))  # nothing opaque to compare


# --- the reveal ------------------------------------------------------------------------------------


def test_the_reveal_reads_the_made_up_violetta():
    reader = RevealReader(_sprite("special"), _sprite("plain"))
    assert reader.slot() is None
    reader.update(GREY, SLOT_CENTRES)
    assert reader.slot() == json.loads((FIX / "violetta_meta.json").read_text(encoding="utf-8"))["target"]


def test_the_arrow_decides_when_it_dominates_and_the_face_otherwise():
    reader = RevealReader(_sprite("special"), _sprite("plain"))
    reader.frames = 1
    reader.totals[:] = [0.0, 0.0, 0.5, 0.0]
    reader.arrow[:] = [250.0, 100.0, 0.0, 0.0]
    assert reader.slot() == 0
    reader.arrow[:] = [250.0, 101.0, 0.0, 0.0]
    assert reader.slot() == 2


def test_other_than_four_slots_are_not_read():
    reader = RevealReader(_sprite("special"), _sprite("plain"))
    reader.update(GREY, SLOT_CENTRES[:3])
    assert reader.frames == 0


def test_a_sprite_larger_than_the_region_does_not_fit():
    assert masked_score(GREY[:10, :10], _sprite("special")) == NO_FIT


# --- the network -----------------------------------------------------------------------------------


class _Net:
    """Keeps what it is given; its heatmap has one peak."""

    def __init__(self):
        self.blobs = []

    def setInput(self, blob):
        self.blobs.append(blob)

    def forward(self):
        maps = np.full((1, 4, 50, 110), -9.0, np.float32)
        maps[0, 1:] = 0.0
        maps[0, 0, 20, 30] = 2.0
        return maps


def test_the_network_finds_the_four_figures_at_rest():
    finder = FigureFinder(load_figure_net(read_manifest(MANIFEST).entry(VIOLETTA_MODEL_ID)))
    figures = []
    for k in range(3):
        figures = finder.figures(_window(f"msea_answer_{k}"), k * FRAME_S)
    xs = sorted(x for x, _y, _scale, _score in figures[:4])
    assert all(abs(x - centre) <= 10 for x, centre in zip(xs, SLOT_CENTRES, strict=True))


def test_the_network_sees_the_last_three_crops_and_starts_again_after_a_stall():
    net = _Net()
    finder = FigureFinder(net)
    levels = []
    for level, t in ((50, 0.0), (100, 0.1), (150, 0.2), (200, 0.3), (250, 0.9)):
        assert finder.figures(np.full((WINDOW_H, WINDOW_W, 3), level, np.uint8), t) == [
            ((30.5) * 4, (20.5) * 4 + 62, 1.0, pytest.approx(0.8808, abs=1e-4))
        ]
        levels.append([round(float(net.blobs[-1][0, 3 * k].mean()) * 255) for k in range(NET_STACK)])
    assert levels == [[50, 50, 50], [50, 50, 100], [50, 100, 150], [100, 150, 200], [250, 250, 250]]


def test_the_strongest_peaks_are_kept_and_neighbours_are_one():
    maps = np.full((4, 50, 110), -9.0, np.float32)
    maps[1:] = 0.0
    for k in range(8):
        maps[0, 10, 5 + 12 * k] = k * 0.2
        maps[0, 11, 6 + 12 * k] = k * 0.2 - 0.05  # beside the peak
    figures = decode(maps)
    assert len(figures) == MAX_FIGURES
    assert [round((x / 4 - 5.5) / 12) for x, _y, _scale, _score in figures] == [7, 6, 5, 4, 3, 2]
    assert decode(np.full((4, 50, 110), -9.0, np.float32)) == []


def test_a_network_file_the_manifest_does_not_describe_is_not_used(tmp_path):
    entry = read_manifest(MANIFEST).entry(VIOLETTA_MODEL_ID)
    with pytest.raises(ModelError) as missing:
        load_figure_net(replace(entry, file=tmp_path / "none.onnx"))
    assert missing.value.fault is ModelFault.MISSING
    other = tmp_path / "other.onnx"
    other.write_bytes(b"another network")
    with pytest.raises(ModelError) as wrong:
        load_figure_net(replace(entry, file=other))
    assert wrong.value.fault is ModelFault.WRONG_FILE


def test_a_file_opencv_cannot_read_is_no_model():
    def unreadable(_path):
        raise cv2.error("no graph")

    with pytest.raises(ModelError) as error:
        load_figure_net(read_manifest(MANIFEST).entry(VIOLETTA_MODEL_ID), read_net=unreadable)
    assert error.value.fault is ModelFault.UNREADABLE


# --- the turns -------------------------------------------------------------------------------------


class _Finder:
    def __init__(self):
        self.now = REST

    def figures(self, _window, _t=None):
        return self.now


class _Round:
    """Drives a tracker through a made round."""

    def __init__(self, **kwargs):
        self.finder = _Finder()
        self.tracker = ViolettaTracker(self.finder, **kwargs)
        self.t = 0.0

    def show(self, window, frames, figures=REST):
        """``frames`` frames of ``window``; the turns answered meanwhile."""
        results = []
        self.finder.now = figures
        for _ in range(frames):
            self.t += FRAME_S
            result = self.tracker.update(window, self.t)
            if result is not None:
                results.append(result)
        return results

    def walk(self, mapping, seconds=4.4):
        """One move, buttons grey."""
        for k in range(round(seconds / FRAME_S)):
            way = float(np.clip((k * FRAME_S - 1.0) / 2.0, 0.0, 1.0))
            figures = []
            for start, end in enumerate(mapping):
                x = SLOT_CENTRES[start] + (SLOT_CENTRES[end] - SLOT_CENTRES[start]) * way
                figures.append((x, REST_Y + 25 * start * way * (1 - way), 1.0, 0.9))
            self.show(GREY, 1, figures)


def test_her_slot_follows_every_shuffle():
    game = _Round(start_slot=0)
    slots = []
    for mapping in ((1, 2, 3, 0), (3, 0, 1, 2)):
        game.walk(mapping)
        slots += [(result.turn, result.slot) for result in game.show(CYAN, 10)]
        game.show(GREY, 3)
    assert slots == [(0, 1), (1, 0)]
    assert [result.missed_gap_s for result in game.tracker.results] == [None, None]


def test_one_cyan_frame_is_not_the_answer_window():
    game = _Round(start_slot=0)
    game.walk((1, 2, 3, 0))
    assert game.show(CYAN, 1) == []
    game.show(GREY, 1)
    assert len(game.show(CYAN, 2)) == 1


def test_cyan_after_too_short_a_shuffle_is_not_a_turn():
    game = _Round(start_slot=0)
    game.walk((0, 1, 2, 3), seconds=MIN_SHUFFLE_S - 0.2)
    assert game.show(CYAN, 5) == []
    assert game.tracker.turn == 0


def test_a_missed_answer_window_loses_her_slot():
    game = _Round(start_slot=0)
    game.walk((1, 2, 3, 0))
    game.show(CYAN, 5)
    game.show(GREY, round(MAX_TURN_GAP_S / FRAME_S))
    game.walk((1, 2, 3, 0))
    (result,) = game.show(CYAN, 5)
    assert result.slot is None
    assert result.missed_gap_s is not None
    assert result.missed_gap_s > MAX_TURN_GAP_S


def test_the_reveal_is_read_until_the_figures_move_and_gives_the_start():
    reveal = RevealReader(_sprite("special"), _sprite("plain"))
    game = _Round(reveal=reveal)
    game.show(GREY, 5)
    assert reveal.frames == 5
    game.walk((1, 2, 3, 0))
    read = reveal.frames
    game.show(GREY, 5)
    assert reveal.frames == read  # they have moved: the reveal is over
    (result,) = game.show(CYAN, 5)
    assert result.slot == result.moves[0][3]  # the simulator's made-up one stands in slot 3


def test_without_a_start_slot_there_is_no_answer_to_click():
    game = _Round()
    game.walk((1, 2, 3, 0))
    (result,) = game.show(CYAN, 5)
    assert result.slot is None
    assert result.moves == [[1, 2, 3, 0]]


def test_a_crop_without_the_window_is_not_looked_at():
    game = _Round(start_slot=0, frame_sprite=_sprite("frame"))
    game.walk((1, 2, 3, 0))
    asked = np.zeros_like(CYAN)
    asked[260:300] = (200, 200, 0)  # a cyan row, as the passed dialog's OK button: but no window
    assert buttons_active(asked)
    assert game.show(asked, 5) == []
    assert game.tracker.turn == 0
